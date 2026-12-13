---
title: Concurrent writers
summary: Four workers append to one event log without losing a write, on a store where compare-and-swap is not available.
kind: code
minutes: 8
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#IfNoneMatch"
- "target/botocore/data/s3/service-2.json#IfMatch"
- "docs/evidence/semantics.py"
concepts: [consistency, conditional-requests]
assumes: [ETags and conditional requests]
runtime: {timeout: 60}
s3:
  buckets:
  - name: data
checks:
- id: all
  type: objects
  title: "`events/` holds 400 events numbered 1 to 400, none missing"
  prefix: events/
  count: 400
  where: {key_regex: '^events/000(?!000)([0-3]\d\d|400)\.json$'}
  pass: 400 events, numbered 1 to 400 without a gap.
  hint: Each event is one object, `events/000001.json` to `events/000400.json`. An event written to a number another worker also wrote is gone.
- id: bodies
  type: objects
  title: Every event says which worker recorded it
  prefix: events/
  where: {body_json: {worker: "*", n: "*"}}
  all: true
  hint: 'Keep the event body the starter writes, `{"worker": w, "n": n}`.'
- id: exit
  type: exit
  title: The program finished without an error
hints:
- Read the counter, add one, write it back: two workers can read the same value before either writes. The store accepts both PUTs.
- A PUT with `IfNoneMatch="*"` succeeds only if the key does not exist yet; otherwise the store answers 412 PreconditionFailed.
- Or make collisions impossible: give each worker numbers no other worker can pick.
---

Four workers record events into one log. Each event is an object numbered in
order, `events/000001.json`, `events/000002.json`, ..., because the reporting
job replays the log in order and stops at the first missing number. To get
the next number, a worker reads `counter.json`, adds one and writes it back.

Run the starter. Every worker reports success: 400 events recorded, no errors.
The bucket holds about a hundred. The rest were overwritten without a trace.

## Last writer wins, silently

An object store has no locks and no transactions. Each `PUT` replaces the whole
object atomically with read-after-write consistency (AWS S3, Ceph RGW, and
StorageGRID all guarantee this for new writes). When two `PUT`s race on the
same key, both return `200` and whichever finishes last silently overwrites the
other:

```text
worker A: GET counter -> 7          PUT counter 8   PUT events/7 (A)
worker B:     GET counter -> 7          PUT counter 8   PUT events/7 (B)
result:   counter 8, events/7 holds B's event, A's event is gone
```

Any read-modify-write loop on a shared object—a counter, a JSON index, a
"latest" pointer—loses updates the same way.

## Conditional writes and store differences

HTTP preconditions let the store arbitrate races atomically:

- `If-None-Match: *` on `PUT` (**create-only**): write only if no object exists
  at this key; otherwise return `412 Precondition Failed`.
- `If-Match: <etag>` on `PUT` (**compare-and-swap**): write only if the object
  still has this exact ETag; otherwise return `412`.

AWS S3 supports both. On this Ceph RGW 19.2 gateway, `If-None-Match: *` works,
whereas `If-Match` on `PUT` returns `412` even when the ETag matches—so a
compare-and-swap counter loop will never make progress here.

Instead of updating a shared counter, design writes so no two workers ever
overwrite the same key:

- **Create-only claims (`IfNoneMatch="*"`).** Each worker tries to claim the
  next event key with `IfNoneMatch="*"`. On `412 PreconditionFailed`, it
  advances to the next number and retries. No write is ever clobbered.
- **Partitioned keys.** Assign each worker a disjoint slice of numbers (such as
  `w + 1, w + 5, w + 9, ...` for worker `w` of four). Zero contention, though
  it requires knowing the worker count up front.

(Do not rely on `threading.Lock`—it hides the race inside a single Python
process and breaks completely once workers run across multiple containers.)

## The task

Update `record()` so all four workers write 400 events at `events/000001.json`
through `events/000400.json` with zero gaps and zero lost updates. Keep the
existing JSON event body (`{"worker": w, "n": n}`). You can remove the shared
counter entirely.
