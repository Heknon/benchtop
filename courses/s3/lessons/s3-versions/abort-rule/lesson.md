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
parts are stored and counted against the bucket, but no listing of objects
shows them: `ListObjectsV2` lists completed objects only. A backup job that
crashes once a night leaves one more set of parts every night, and the bucket
grows while its object count stays flat.

The `s3-data` track fixes this in the uploader (abort on failure) and with a
sweep script. Neither helps when the process is killed before it can clean up.
The store can do it for you with a lifecycle action:

```json
{"ID": "abort-stale-uploads",
 "Status": "Enabled",
 "Filter": {"Prefix": ""},
 "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1}}
```

**`AbortIncompleteMultipartUpload`** aborts every upload still open the given
number of days after it was **initiated** (started with
`CreateMultipartUpload`), and frees its parts. It acts on uploads only:
completed objects are never touched, including one with the same key as an
open upload.

### Choosing the filter and the days

This is one of the few rules where an empty filter is what you want: an
abandoned upload is waste wherever it is. Filters on tags are not allowed with
this action (an upload has no tags until it completes); this lab refuses them
with `InvalidRequest`.

Pick `DaysAfterInitiation` longer than your slowest legitimate upload. A large
upload over a slow link can take hours; a week is a common choice in
production. AWS recommends having this rule on every bucket that receives
multipart uploads.

The trap is putting it in the same rule as an `Expiration`. With an empty
filter, that rule also expires every object in the bucket.

### The task

The `data` bucket holds three completed objects and three uploads that were
started and abandoned, 4 MiB of parts in all (one of them for a key that also
exists as a completed object). Add a rule that aborts uploads one day after
they started, anywhere in the bucket, and expires nothing.

The checker waits up to three lab days, then counts open uploads, reads the
gateway's own count of upload metadata (`rgw.multimeta` in the admin API's
bucket stats), and looks for the completed objects.
