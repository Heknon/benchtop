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

### Last writer wins, silently

An object store has no locks and no transactions. Each PUT replaces the whole
object atomically, reads after a PUT see it (AWS S3, Ceph RGW and StorageGRID
all give read-after-write consistency for new writes), and when two PUTs race,
the one that finishes last is the object. Measured on this store: eight
concurrent PUTs to one key all succeed, and one body survives.

```text
worker A: GET counter -> 7          PUT counter 8   PUT events/7 (A)
worker B:     GET counter -> 7          PUT counter 8   PUT events/7 (B)
result:   counter 8, events/7 holds B's event, A's event is gone
```

Any read-modify-write of a shared object loses updates this way: a counter,
a JSON index, a "latest" pointer.

### Conditional writes, and where they differ

HTTP has preconditions for this. `If-None-Match: *` on a PUT means "only if
the key does not exist yet" (create-only). `If-Match: <etag>` means "only if
the object is still the version I read" (compare-and-swap). When the
condition fails, the store answers `412 Precondition Failed` and writes
nothing.

Support is not uniform. AWS S3 documents both on PUT. On this lab's Ceph RGW
(19.2.3), `If-None-Match: *` works, and `If-Match` on a PUT answers 412
**whether or not the ETag matches**, so a compare-and-swap loop built on it
never succeeds here. StorageGRID and other stores have their own
answers; test yours before you depend on either (the last lesson of this
track builds such a test).

So here you can't safely update a shared counter. You can design so that no
object is ever written by two workers:

- **create-only claims**: each event is a new object, and the PUT carries
  `If-None-Match: *`. If another worker already took that number, the store
  refuses with 412 and the worker tries the next number. No write is ever
  replaced.
- **partitioned keys**: give each worker a share of the key space no one else
  can write, such as numbers `w + 1, w + 5, w + 9, ...` for worker `w` of
  four, or a prefix per worker.

Create-only claims cost extra requests when workers contend for the same
numbers; partitioned keys cost nothing, but need a fixed set of workers.
Note that a `threading.Lock` would pass this lab, where the workers are
threads of one program, and fix nothing in production, where they run on
different machines.

### The task

Change `record()` so that four workers record their 400 events as
`events/000001.json` to `events/000400.json`, with no number missing and no
event overwritten. Keep the event body. The shared counter can go.
