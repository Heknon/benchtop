---
title: Multipart uploads by hand
summary: Upload a 24 MiB object in three 8 MiB parts with create, upload part and complete, and see what the store keeps.
kind: code
minutes: 9
stage: happy
sources:
- "target/botocore/data/s3/service-2.json#CreateMultipartUpload"
- "target/botocore/data/s3/service-2.json#UploadPart"
- "target/botocore/data/s3/service-2.json#CompleteMultipartUpload"
concepts: [multipart-upload, etags]
assumes: [Your first object]
runtime: {timeout: 60}
s3:
  buckets:
  - name: data
checks:
- id: stored
  type: objects
  title: "`backups/db.dump` exists and is 24 MiB (25,165,824 bytes)"
  keys: [backups/db.dump]
  where: {size: 25165824}
  hint: The object appears only when the upload is completed; until then, the parts are stored but there is no object.
- id: three-parts
  type: requests
  title: The bytes went up in three UploadPart requests
  op: UploadPart
  status: 200
  count: 3
  label: successful UploadPart
  hint: 24 MiB in parts of 8 MiB is three parts, numbered 1, 2 and 3.
- id: no-put
  type: requests
  title: No single PutObject carried the data
  op: PutObject
  count: {max: 0}
- id: completed
  type: requests
  title: The upload was completed
  op: CompleteMultipartUpload
  status: 200
  count: 1
  label: successful CompleteMultipartUpload
  hint: CompleteMultipartUpload takes the list of parts, each with its `PartNumber` and the `ETag` UploadPart returned.
- id: etag
  type: output
  title: The program printed the object's multipart ETag (it ends in `-3`)
  regex: '[0-9a-f]{32}-3"?\s*$'
  fail: No line of output ends with a 32-hex-digit ETag followed by `-3`.
- id: no-open-uploads
  type: uploads
  title: No multipart upload is left open
  count: 0
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`upload_part` needs the `UploadId` from `create_multipart_upload`, a `PartNumber` (1 to 10,000) and the part's bytes."
- "Collect `{'PartNumber': n, 'ETag': response['ETag']}` for each part, in order."
- "`complete_multipart_upload(..., MultipartUpload={'Parts': parts})` returns the ETag of the finished object."
---

A single `PutObject` sends the entire object in one HTTP request. For a few
megabytes that is fine. For a 2 GB database dump, a dropped connection at
1.9 GB forces you to restart from byte zero, and a single connection leaves
available bandwidth idle. Above 5 GB, AWS does not even allow a single
`PutObject`.

A **multipart upload** breaks a large object into numbered parts that can be
uploaded independently (even in parallel), then asks the store to assemble them
into one object:

```text
1. CreateMultipartUpload  -> UploadId
2. UploadPart 1 (8 MiB)   -> ETag "a1..."
   UploadPart 2 (8 MiB)   -> ETag "b2..."   (any order or in parallel)
   UploadPart 3 (8 MiB)   -> ETag "c3..."
3. CompleteMultipartUpload(UploadId, [1:"a1..", 2:"b2..", 3:"c3.."])
                          -> object appears atomically
```

```python
upload_id = s3.create_multipart_upload(Bucket=bucket, Key=key)["UploadId"]
r = s3.upload_part(
    Bucket=bucket, Key=key, UploadId=upload_id, PartNumber=1, Body=chunk
)
parts.append({"PartNumber": 1, "ETag": r["ETag"]})
resp = s3.complete_multipart_upload(
    Bucket=bucket, Key=key, UploadId=upload_id, MultipartUpload={"Parts": parts}
)
```

If one part fails mid-transfer, you only retry that part. Until
`CompleteMultipartUpload` succeeds, the object is completely invisible to
readers: `ListObjectsV2` does not show it and `GetObject` returns `NoSuchKey`,
even though the store is already holding every part you uploaded.

## Rules that trip people up

- **1-based part numbers (1 to 10,000).** Starting at `0` fails immediately.
  Re-uploading an existing `PartNumber` replaces that part cleanly.
- **5 MiB minimum per part—checked at `Complete`.** Every part except the last
  must be at least 5 MiB. Because parts can arrive in any order, the store does
  not know which part is last until `CompleteMultipartUpload`—so a 1 MiB first
  part is accepted during upload and then fails at the very end with
  `EntityTooSmall`.
- **Sorted ETags at `Complete`.** `CompleteMultipartUpload` requires the list
  of `{"PartNumber": n, "ETag": etag}` dicts in ascending `PartNumber` order.
  Passing a mismatched ETag fails with `InvalidPart`.

## Why multipart ETags end with `-<parts>`

For a single-part unencrypted upload, the ETag is the MD5 of the object's
bytes. For a multipart object, the store does not re-hash the entire assembled
file; instead, it computes the MD5 of the concatenated binary MD5s of all parts
and appends `-<part_count>` (for example, `"daebcb5e72f14b690c18018c9f92af05-2"`
for a two-part object). That is why comparing an object's ETag against a local
file MD5 breaks the moment uploads switch to multipart.

## The task

The starter creates a 24 MiB `data` buffer and starts a multipart upload for
`backups/db.dump`, then leaves it open. Finish the upload in 8 MiB (`PART`)
chunks: send all three parts, complete the upload, and print the ETag returned
by `complete_multipart_upload`.

The checks verify the final object's size, count your `UploadPart` and
`CompleteMultipartUpload` requests, confirm the printed ETag ends in `-3`, and
check that no open multipart upload was left behind.
