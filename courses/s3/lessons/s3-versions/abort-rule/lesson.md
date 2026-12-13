---
title: Cleaning up abandoned uploads
summary: Let the store abort multipart uploads nobody finished, so their parts stop taking space.
kind: code
minutes: 5
stage: options
sources:
- "target/botocore/data/s3/service-2.json#AbortIncompleteMultipartUpload"
- "target/botocore/data/s3/service-2.json#ListMultipartUploads"
concepts: [abort-mpu-rule, incomplete-multipart]
assumes: [Your first lifecycle rule]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
    objects:
    - {key: backups/db-2026-12-09.tar, size: 40000}
    - {key: backups/db-2026-12-10.tar, size: 40000}
    - {key: media/intro.mp4, size: 60000}
    uploads:
    - {key: backups/db-2026-12-10.tar, parts: 1, part_size: 1048576}
    - {key: backups/db-2026-12-11.tar, parts: 2, part_size: 1048576}
    - {key: media/keynote.mp4, parts: 1, part_size: 1048576}
  wait_days: 3
checks:
- id: no-uploads
  type: uploads
  title: After the wait, no multipart upload is left open
  count: 0
  hint: The three uploads are under two different prefixes.
- id: stats
  type: stats
  title: The gateway's bucket stats show no incomplete uploads (`rgw.multimeta`)
  field: multimeta_objects
  value: 0
- id: objects-kept
  type: objects
  title: Every completed object is still there
  keys: [backups/db-2026-12-09.tar, backups/db-2026-12-10.tar, media/intro.mp4]
  hint: Aborting an upload never touches a completed object, even one with the same key. Another action in the rule would.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "The action is `'AbortIncompleteMultipartUpload': {'DaysAfterInitiation': 1}`."
- "Which filter matches every key in the bucket?"
- "The starter prints the open uploads: their keys and how much they hold."
---

A multipart upload that is never completed or aborted stays open forever. Its
parts are stored and billed against the bucket, yet `ListObjectsV2` never shows
them because an open upload is not an object. A backup job that crashes once a
night leaks another set of invisible parts every night, making storage climb
while the object count stays flat.

Aborting on error in application code helps, but a `SIGKILL`, power loss, or
crashed container never runs an `except` block. The store itself can clean up
abandoned uploads automatically with a lifecycle rule:

```json
{
  "ID": "abort-stale-uploads",
  "Status": "Enabled",
  "Filter": {"Prefix": ""},
  "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 7}
}
```

**`AbortIncompleteMultipartUpload`** aborts any multipart upload still open
`DaysAfterInitiation` days after `CreateMultipartUpload` and frees all of its
stored parts. It only touches incomplete uploads—completed objects are never
affected, even if a completed object shares the exact same key.

## Choosing the filter and window

- **Use a bucket-wide filter (`{"Prefix": ""}`).** Abandoned uploads are pure
  waste under any prefix, and tag filters are forbidden with this action
  (uploads do not have tags until completion; the store rejects them with
  `InvalidRequest`).
- **Pick a window longer than your slowest legitimate upload.** Seven days is a
  common production default. Adding this rule to every bucket that accepts
  multipart uploads is a cheap safety net.
- **Keep it in its own rule.** Never combine `AbortIncompleteMultipartUpload`
  and `Expiration` inside the same bucket-wide rule—the empty filter would
  expire every completed object in the bucket too.

## The task

The `data` bucket holds three completed objects and three abandoned multipart
uploads totaling 4 MiB of hidden parts (including one upload whose key matches
an already-completed object). Add a lifecycle rule that aborts incomplete
uploads anywhere in the bucket 1 day after initiation without expiring any
objects.

The checker waits up to three lab days, then verifies that zero open uploads
remain, the gateway's multipart metadata counter (`rgw.multimeta`) drops to 0,
and all three completed objects are still intact.
