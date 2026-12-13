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

The newsletter team wants to move `drafts/2026-q4/` to `published/2026-q4/`.
On a local filesystem that is a single atomic `rename` call. In S3 there is no
rename operation: there are no directories to rename, and an object's key is
immutable. "Moving" a prefix means copying every object to its new key and
deleting the old keys afterwards.

## Server-side copies with `CopyObject`

Downloading each object and uploading it again wastes double the network
bandwidth and drops the original `Content-Type` and user metadata unless you
manually re-send them. **`CopyObject`** tells the store to copy the object
internally—no bytes cross your client, and headers and metadata are preserved
automatically:

```python
s3.copy_object(
    Bucket=bucket,
    Key=dst_key,
    CopySource={"Bucket": bucket, "Key": src_key},
)
```

Pass `CopySource` as a dictionary `{"Bucket": ..., "Key": ...}` rather than a
`"bucket/key"` string: `boto3` URL-encodes the dict form safely, avoiding bugs
with spaces or special characters in keys. And when rewriting keys, prefer
`new_prefix + key.removeprefix(old_prefix)` over `.replace()`, which can
accidentally alter substrings later in the key.

| Option | Effect |
|---|---|
| `MetadataDirective="COPY"` (default) | copies `Content-Type` and user metadata from the source |
| `MetadataDirective="REPLACE"` | replaces headers with those passed in this request |
| `CopySourceIfMatch=etag` | copies only if the source still has this ETag |

A single `CopyObject` supports objects up to 5 GB on AWS. Larger objects must
be copied as a multipart upload using **`UploadPartCopy`** for each byte range;
`boto3`'s `s3.copy(...)` handles that automatically above its multipart
threshold.

## A move is not atomic

Between the first copy and the last delete, readers can see objects in both
locations—and a crash halfway leaves both prefixes partially populated. Follow
two rules to keep moves safe:

1. **Copy everything first, then delete.** Only delete originals once you know
   their copies succeeded, and design the script to be safe to re-run.
2. **Batch deletes with `DeleteObjects`.** Delete up to 1,000 keys per request
   and inspect `r.get("Errors", [])`, since `DeleteObjects` returns HTTP 200
   even when individual keys fail.

If your application frequently renames folders or objects, store objects under
stable IDs (like UUIDs) and keep the mutable path or display name in a database
or manifest instead.

## The task

Move all 120 posts under `drafts/2026-q4/` to `published/2026-q4/` (keeping
their filenames) using server-side `CopyObject` calls, then remove the
originals in a single batched `DeleteObjects` request. Leave
`drafts/2027-q1/` and `drafts/2026-q4-old.txt` untouched.

The checks inspect the final bucket contents and verify that your program used
`CopyObject` and `DeleteObjects` with zero `GetObject`, `PutObject`, or single
`DeleteObject` calls.
