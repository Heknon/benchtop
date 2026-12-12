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

A single `PutObject` sends the whole object in one request. For a few
megabytes that is fine. For a 2 GB database dump it means one long request
that, if the connection drops at 1.9 GB, starts again from zero, and that uses
one connection when the network could carry several. AWS caps a single PUT at
5 GB; above that there is no choice.

A **multipart upload** splits the object into parts that travel as separate
requests, then asks the store to stitch them together:

```text
CreateMultipartUpload  -> UploadId
UploadPart 1 (8 MiB)   -> ETag "a1..."
UploadPart 2 (8 MiB)   -> ETag "b2..."     parts can go in any
UploadPart 3 (8 MiB)   -> ETag "c3..."     order, or at once
CompleteMultipartUpload(UploadId, [1:"a1..", 2:"b2..", 3:"c3.."])
                       -> the object exists
```

```python
upload_id = s3.create_multipart_upload(Bucket=bucket, Key=key)["UploadId"]
r = s3.upload_part(Bucket=bucket, Key=key, UploadId=upload_id,
                   PartNumber=1, Body=chunk)
parts.append({"PartNumber": 1, "ETag": r["ETag"]})
s3.complete_multipart_upload(Bucket=bucket, Key=key, UploadId=upload_id,
                             MultipartUpload={"Parts": parts})
```

A failed part is retried on its own. Until `CompleteMultipartUpload`, the key
does not exist for readers: a listing doesn't show it and a GET answers
`NoSuchKey`, although every part sent so far is stored.

### The rules

- Part numbers run from 1 to 10,000. Every part except the last must be at
  least 5 MiB. The store checks this at **complete**, not when the small part
  arrives: on this gateway, a 1 MiB first part was accepted and the complete
  then failed with `EntityTooSmall`, after every byte had been uploaded.
- Complete lists each part's number and the ETag that `UploadPart` returned
  for it, in ascending order. A wrong ETag fails the complete with `InvalidPart`.
- Uploading the same part number again replaces that part.

### The ETag of a multipart object

For a simple upload, the ETag is the MD5 of the bytes (for unencrypted
objects). For a multipart object it is not: it is the MD5 of the parts' MD5s
joined together, followed by `-` and the number of parts. This gateway
returned `"daebcb5e72f14b690c18018c9f92af05-2"` for a two-part object. Code
that compares the ETag with a local MD5 of the file fails on every large
upload; you will verify content properly in the checksums lesson.

### The task

Upload the 24 MiB `data` the starter builds to `backups/db.dump` as a
multipart upload in parts of 8 MiB (`PART`): create the upload, send each part,
complete it, and print the ETag the complete returns. The starter already
creates the upload, and leaves it open.

The checks look at the object's size, count the `UploadPart` and complete
requests your program sent, and list the bucket's open uploads.
