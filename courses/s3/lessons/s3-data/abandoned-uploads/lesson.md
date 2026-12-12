---
title: Uploads nobody finished
summary: A multipart upload that is never completed or aborted keeps its parts, invisible and still stored. Abort on failure, and sweep what others left.
kind: code
minutes: 8
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#ListMultipartUploads"
- "target/botocore/data/s3/service-2.json#AbortMultipartUpload"
- "target/botocore/data/s3/service-2.json#MultipartUpload"
concepts: [incomplete-multipart, multipart-upload]
assumes: [Multipart uploads by hand]
runtime:
  timeout: 60
  env: {STALE_AFTER_S: "2"}
s3:
  pause_s: 3
  buckets:
  - name: data
    objects:
    - {key: backups/2026-12-10/users.dump, size: 6291456}
    uploads:
    - {key: backups/2026-12-10/events.dump, parts: 2, part_size: 1048576}
    - {key: backups/2026-12-11/orders.dump, parts: 1, part_size: 1048576}
checks:
- id: completed
  type: objects
  title: Today's `users` and `orders` dumps are stored (6 MiB each)
  prefix: backups/2026-12-12/
  keys: [backups/2026-12-12/users.dump, backups/2026-12-12/orders.dump]
  where: {size: 6291456}
- id: no-events
  type: objects
  title: The failed `events` dump did not become an object
  prefix: backups/2026-12-12/
  absent: [backups/2026-12-12/events.dump]
- id: aborted-own
  type: requests
  title: The upload that failed was aborted
  op: AbortMultipartUpload
  key_prefix: backups/2026-12-12/events.dump
  count: {min: 1}
  label: AbortMultipartUpload for today's events dump
  fail: Nothing aborted the multipart upload of `backups/2026-12-12/events.dump` after its source failed.
  hint: The exception leaves `upload()` between UploadPart and Complete. What runs on the way out?
- id: swept
  type: requests
  title: The sweep aborted the uploads earlier runs left behind
  op: AbortMultipartUpload
  key_prefix: backups/2026-12-10/events.dump
  status: 204
  count: {min: 1}
  label: successful AbortMultipartUpload of the 2026-12-10 events upload
  fail: The upload of `backups/2026-12-10/events.dump`, left open by an earlier run, was never aborted.
  hint: Uploads are not objects; ListObjectsV2 never shows them. Another listing call does.
- id: none-open
  type: uploads
  title: No multipart upload is left open in the bucket
  count: 0
- id: multimeta
  type: stats
  title: The gateway's bucket stats show no incomplete uploads (`rgw.multimeta`)
  field: multimeta_objects
  value: 0
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`try: ... except BaseException: abort; raise` (or `finally` with a flag) makes sure an upload never outlives a failure."
- "`list_multipart_uploads` returns `Uploads`, each with `Key`, `UploadId` and `Initiated` (a timezone-aware datetime). It pages like a listing."
- "`abort_multipart_upload(Bucket=..., Key=..., UploadId=...)` deletes the parts of one upload."
---

A nightly backup job uploads three dumps as multipart uploads. One night the
source of the `events` dump disappears halfway through: the exception
propagates, the job logs "failed" and moves on. Nothing looks wrong. The
bucket listing shows the two good dumps and no partial third one.

But the store is still holding the part that arrived. A multipart upload has
three possible ends: **completed** (the parts become an object), **aborted**
(the parts are deleted), or neither. An upload that is neither stays open
indefinitely, with every part stored:

```text
CreateMultipartUpload ──> UploadPart 1 ──> (exception)
                               │
            nobody calls Complete or Abort
                               │
             part 1 stays stored; no object;
             ListObjectsV2 never shows it
```

`ListObjectsV2` lists objects, and an open upload is not one, so a job that
checks its bucket by listing it never notices. Run that job every night with
a flaky source and the hidden bytes pile up. Only two places see them:

- `ListMultipartUploads`, which lists open uploads with their `Key`,
  `UploadId` and `Initiated` time;
- the store's own accounting. On Ceph RGW, bucket stats count open uploads
  under `rgw.multimeta`, separately from the objects in `rgw.main`. With the
  starter, this lab's bucket ends with `rgw.multimeta` at 3, one per
  abandoned upload.

### Two defences

**Abort on failure.** Whoever creates an upload is responsible for ending it.
Wrap everything between create and complete, and abort when anything raises:

```python
upload_id = s3.create_multipart_upload(Bucket=bucket, Key=key)["UploadId"]
try:
    ...  # upload parts, complete
except BaseException:
    s3.abort_multipart_upload(Bucket=bucket, Key=key, UploadId=upload_id)
    raise
```

This does not cover a process that is killed outright, a machine that loses
power, or code you don't control. So, also:

**Sweep what is left.** List the open uploads and abort the ones started long
enough ago that nobody can still be working on them. In production that age
is hours or a day. A lifecycle rule (`AbortIncompleteMultipartUpload`, in the
versioning and lifecycle track) does the same on the store's side, and is the
better long-term answer; a sweep in code still helps when you can't change the
bucket's configuration or need it gone now.

### The task

The bucket starts with one finished dump from 2026-12-10 and two uploads
earlier runs never finished. Fix the job so that:

1. `sweep()` aborts every open upload in the bucket older than `STALE_AFTER`
   (the lab sets it to 2 seconds through `STALE_AFTER_S`, and the seeded
   uploads are a few seconds old when your program starts);
2. `upload()` aborts its own upload when anything between create and complete
   fails, and still lets the error reach the caller.

Today's `users` and `orders` dumps must still be stored. The checks list the
bucket's open uploads, read the gateway's bucket stats, and look for the abort
requests in the request list.
