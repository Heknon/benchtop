---
title: Copying and "renaming"
summary: Move 120 objects to a new prefix with server-side copies and one batched delete, without downloading a byte.
kind: code
minutes: 7
stage: options
sources:
- "target/botocore/data/s3/service-2.json#CopyObject"
- "target/botocore/data/s3/service-2.json#UploadPartCopy"
- "target/botocore/data/s3/service-2.json#MetadataDirective"
- "target/botocore/data/s3/service-2.json#DeleteObjects"
concepts: [server-side-copy, no-rename]
assumes: [Keys, prefixes and the folder illusion]
runtime: {timeout: 60}
s3:
  buckets:
  - name: data
    objects:
    - generate:
        count: 120
        key: "drafts/2026-q4/post-{i:03d}.md"
        body: "# Post {n}\n\nWritten by {author} for the Q4 newsletter.\n"
        content_type: text/markdown
        metadata: {author: "{author}"}
        vars: {author: [ana, ben, chen]}
    - generate:
        count: 5
        key: "drafts/2027-q1/post-{i:03d}.md"
        body: "# Draft {n} for Q1\n"
        content_type: text/markdown
    - {key: drafts/2026-q4-old.txt, body: "notes from the old Q4 plan", content_type: text/plain}
checks:
- id: moved
  type: objects
  title: All 120 posts are under `published/2026-q4/`, with their original names
  prefix: published/2026-q4/
  count: 120
  keys: [published/2026-q4/post-000.md, published/2026-q4/post-119.md]
- id: metadata
  type: objects
  title: The moved posts kept their Content-Type and `author` metadata
  prefix: published/2026-q4/
  keys: [published/2026-q4/post-000.md, published/2026-q4/post-001.md, published/2026-q4/post-119.md]
  where: {content_type: text/markdown, metadata: {author: "~^(ana|ben|chen)$"}}
  hint: Whatever creates the new object decides its headers. Which operation takes them from the source?
- id: old-empty
  type: objects
  title: "`drafts/2026-q4/` is empty"
  prefix: drafts/2026-q4/
  count: {max: 0}
- id: neighbours
  type: objects
  title: The neighbours `drafts/2027-q1/` and `drafts/2026-q4-old.txt` are untouched
  prefix: drafts/
  keys: [drafts/2026-q4-old.txt, drafts/2027-q1/post-000.md, drafts/2027-q1/post-004.md]
  count: 6
  hint: A prefix is a plain string match on the start of the key; `drafts/2026-q4` also matches `drafts/2026-q4-old.txt`.
- id: copied
  type: requests
  title: Each post was copied on the server (CopyObject)
  op: CopyObject
  status: 200
  count: {min: 120}
  label: successful CopyObject
- id: no-download
  type: requests
  title: No object was downloaded or uploaded by the program
  op: [GetObject, PutObject]
  count: {max: 0}
  label: GetObject or PutObject
  fail: Your program made GetObject or PutObject requests. A server-side copy needs neither.
- id: batched
  type: requests
  title: The originals were deleted in one DeleteObjects request, not one by one
  op: DeleteObjects
  count: 1
  label: DeleteObjects
- id: no-single
  type: requests
  title: No single DeleteObject requests
  op: DeleteObject
  count: {max: 0}
  label: DeleteObject
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`copy_object(Bucket=..., Key=new_key, CopySource={'Bucket': bucket, 'Key': old_key})` copies inside the store."
- "`copy_object` copies the source's metadata unless you pass `MetadataDirective='REPLACE'`."
- "`delete_objects(Bucket=..., Delete={'Objects': [{'Key': k}, ...]})` takes up to 1,000 keys and reports per-key `Errors`."
---

The newsletter team wants `drafts/2026-q4/` to become `published/2026-q4/`.
On a file system that is one `rename` call. In an object store there is no
rename: there are no directories to rename, and a key is part of an object's
identity, fixed when it was written. "Moving" a prefix means, for every
object under it, writing a new object under the new key and deleting the old
one.

The question is how the new object is written. The obvious way downloads
each object and uploads it again: every byte crosses the network twice, and
the new object gets whatever headers the upload sets, which by default is
`binary/octet-stream` and no user metadata. **CopyObject** asks the store to
do it internally: one request per object, no body in either direction, and the
source's Content-Type and metadata carried over.

```python
s3.copy_object(Bucket=bucket, Key="published/2026-q4/post-000.md",
               CopySource={"Bucket": bucket, "Key": "drafts/2026-q4/post-000.md"})
```

| Option | Effect |
|---|---|
| `MetadataDirective='COPY'` (default) | Content-Type and user metadata copied from the source |
| `MetadataDirective='REPLACE'` | headers taken from this request instead; the way to fix metadata in place |
| `CopySourceIfMatch=etag` | copy only if the source is still that version |

CopyObject handles objects up to 5 GB on AWS. Larger objects are copied as a
multipart upload whose parts are **UploadPartCopy** requests, each naming a
byte range of the source; boto3's `s3.copy(...)` does that for you above its
multipart threshold.

### A rename is not atomic

Between the first copy and the last delete, readers see some objects in both
places, then some in neither list they expect. A crash halfway leaves both
prefixes partly filled. Copy everything first, delete only after every copy
succeeded, and make the job safe to run again. For data that is renamed often,
keep a stable key and put the human-friendly name in your database or in a
manifest object.

Deleting is batched like listing: **DeleteObjects** takes up to 1,000 keys
in one request and answers with per-key `Errors`, which you must read: the
request itself succeeds even when some deletes failed.

### The task

Move every object under `drafts/2026-q4/` (120 posts) to `published/2026-q4/`,
same names after the prefix, with server-side copies, then remove the
originals with batched deletes. Leave everything else under `drafts/` alone.
The checks read the bucket afterwards and count the operations in your
request list.
