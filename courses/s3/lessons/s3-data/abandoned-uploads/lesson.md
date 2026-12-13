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

A nightly backup job uploads three database dumps using multipart uploads. One
night, the source stream for `events.dump` fails halfway through. The job logs
an error and moves on. Everything looks clean—a listing of the bucket shows the
two good dumps and no broken third object.

Yet the store is still holding (and billing for) every part that arrived before
the crash. A multipart upload has three possible endings: **completed** (parts
become an object), **aborted** (parts are freed), or **abandoned** (parts sit
in the store indefinitely):

```text
CreateMultipartUpload ──> UploadPart 1 ──> (exception)
                               │
            nobody calls Complete or Abort
                               │
             part 1 stays stored; no object;
             ListObjectsV2 never shows it
```

Because an open upload is not yet an object, `ListObjectsV2` never shows it.
Only two places reveal abandoned uploads:

- **`ListMultipartUploads`**, which returns each open upload's `Key`,
  `UploadId`, and `Initiated` timestamp. Note that `Initiated` is a
  **timezone-aware** UTC `datetime`, so compare it against
  `datetime.now(timezone.utc)` (a naive `datetime.now()` raises `TypeError`).
- **Store-level bucket stats.** On Ceph RGW, open multipart uploads are tracked
  under `rgw.multimeta` separately from normal objects in `rgw.main`. After
  running the starter, `rgw.multimeta` sits at 3—one for each abandoned upload.

## Two layers of defence

1. **Abort on failure in your uploader.** Whatever creates an upload owns
   closing it. Wrap everything between `create_multipart_upload` and
   `complete_multipart_upload` so any failure aborts the upload before
   re-raising:

```python
upload_id = s3.create_multipart_upload(Bucket=bucket, Key=key)["UploadId"]
try:
    ...  # upload parts, then complete
except BaseException:
    s3.abort_multipart_upload(Bucket=bucket, Key=key, UploadId=upload_id)
    raise
```

2. **Sweep stale uploads.** Client-side `try/except` cannot run if a container
   is `SIGKILL`ed or a host loses power. Periodically list open uploads with
   `list_multipart_uploads` and abort any whose `Initiated` age is older than
   your threshold (hours or a day in production). A bucket lifecycle rule
   (`AbortIncompleteMultipartUpload`) automates this on the store side, while a
   code sweep is still useful when you need immediate cleanup or cannot edit
   bucket configuration.

## The task

The bucket starts with one completed dump from `2026-12-10` and two abandoned
uploads left behind by earlier runs. Fix the job so that:

1. `sweep()` lists open uploads and aborts any older than `STALE_AFTER` (the
   lab sets `STALE_AFTER_S=2`, and the seeded uploads are already a few seconds
   old when your code runs);
2. `upload()` aborts its own multipart upload if anything between create and
   complete raises an error, while still letting the exception propagate.

Today's `users` and `orders` dumps must still complete normally. The checks
verify that no open uploads remain, `rgw.multimeta` drops to 0, and the
expected `AbortMultipartUpload` calls appear in the request list.
