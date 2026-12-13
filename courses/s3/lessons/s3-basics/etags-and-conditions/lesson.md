---
title: ETags and conditional requests
summary: Revalidate a cached object with If-None-Match instead of downloading it again, and write an object only if nobody has created it yet.
kind: code
minutes: 8
stage: options
sources:
- "target/botocore/data/s3/service-2.json#IfNoneMatch"
- "target/botocore/data/s3/service-2.json#ETag"
concepts: [etags, conditional-requests]
assumes: [Your first object]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
    objects:
    - key: config/app.json
      json: {feature_flags: {new_editor: true, bulk_export: false}, max_upload_mb: 512, regions: [eu, us, apac]}
      content_type: application/json
checks:
- id: revalidated
  type: requests
  title: Later reads of `config/app.json` were answered 304 Not Modified
  op: [GetObject, HeadObject]
  status: 304
  count: {min: 2}
  label: Not Modified (304)
  pass: The store answered 304 to the later reads, with no body.
  hint: The store answers 304 only to a request that carries a condition; a plain GET always gets the whole object.
- id: one-download
  type: requests
  title: The config was downloaded once, not on every read
  op: GetObject
  status: 200
  key_prefix: config/
  count: 1
  label: full-download GetObject
  pass: The config's bytes crossed the network once.
  hint: Keep the ETag from the first response, and send it back on the next request.
- id: first-wins
  type: objects
  title: "`locks/nightly-report.lock` still holds the first writer's body, `worker-a`"
  keys: [locks/nightly-report.lock]
  where: {body: worker-a}
  pass: "`locks/nightly-report.lock` holds `worker-a`: the second write did not replace it."
  hint: A plain PUT replaces whatever is there. The store has to refuse the second write.
- id: second-refused
  type: requests
  title: The store refused the second writer with 412 Precondition Failed
  op: PutObject
  status: 412
  count: {min: 1}
  label: refused (412) PutObject
  pass: The second writer's PutObject was answered 412 Precondition Failed.
  hint: Checking first with HEAD and writing afterwards leaves a gap in which another writer can create the object. The condition has to travel with the PUT.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`get_object(..., IfNoneMatch=etag)` raises `ClientError` when the object is unchanged; its HTTP status is in `e.response['ResponseMetadata']['HTTPStatusCode']`."
- "`put_object(..., IfNoneMatch='*')` means: only if no object exists under this key."
- "A refused conditional PUT raises `ClientError` with the code `PreconditionFailed`."
---

A service reads `config/app.json` on every request. The file changes twice a
week, so almost every download pulls down the exact same bytes—wasting
bandwidth and latency. Meanwhile, two copies of a nightly job start at the same
moment and both write `locks/nightly-report.lock`: the second write silently
overwrites the first, and both jobs think they own the lock.

Both problems have the same solution: attach a **condition** to the request so
the store checks state atomically before returning bytes or accepting a write.

## What an ETag actually is

Every object has an **ETag**, a quoted string returned on every `GET`, `HEAD`,
and `PUT`. Whenever an object's bytes change, its ETag changes.

For a small object uploaded in a single `PUT` without server-side encryption,
the ETag happens to be the MD5 hash of the bytes (such as
`"bb6cb5c68df4652941caf652a366f2d8"`). For a multipart upload it is *not* the
file's MD5—it is a hash of the parts' hashes followed by the part count, like
`"daebcb5e72f14b690c18018c9f92af05-2"`. On AWS, objects encrypted with SSE-KMS
also have non-MD5 ETags.

Treat the ETag as an **opaque version token**: compare it with another ETag
from the store, never with an MD5 you computed locally. Comparing ETags to local
MD5 hashes is a classic bug that works in tests and breaks the day uploads grow
large enough to use multipart.

## Conditional reads and writes

| Header | On GET or HEAD | On PUT |
|---|---|---|
| `If-None-Match: <etag>` | return the body only if the ETag differs; otherwise **304 Not Modified** | *(not used)* |
| `If-None-Match: *` | *(not used)* | write only if **no object** exists at this key; otherwise **412 Precondition Failed** |
| `If-Match: <etag>` | return the body only if the ETag matches; otherwise **412** | write only if the current ETag matches (compare-and-swap) |

### Caching reads with `If-None-Match`

```text
1st read:  GET config/app.json                       -> 200 + body + ETag "a1.."
2nd read:  GET config/app.json  If-None-Match: "a1.." -> 304 (no body!)
```

A `304 Not Modified` carries no body, so revalidating a multi-megabyte object
costs just one round trip and a few hundred bytes of headers. Even though 304 is
not an error in HTTP, `boto3` raises `ClientError` for it:

```python
try:
    r = s3.get_object(Bucket=bucket, Key=key, IfNoneMatch=etag)
except ClientError as e:
    if e.response["ResponseMetadata"]["HTTPStatusCode"] == 304:
        return cached_body
    raise
```

### Atomic create-only writes with `If-None-Match: *`

Checking with `HEAD` and then calling `PUT` has a race condition: two workers
can both see `404` and both proceed to `PUT`. Sending `If-None-Match: *` moves
the check inside the store so the decision is atomic:

```text
worker-a:  PUT lock  If-None-Match: *  -> 200 OK  (lock claimed)
worker-b:  PUT lock  If-None-Match: *  -> 412 PreconditionFailed
```

In `boto3`, catch `ClientError` and check specifically for
`PreconditionFailed`:

```python
try:
    s3.put_object(Bucket=bucket, Key=key, Body=owner, IfNoneMatch="*")
    return True
except ClientError as e:
    if e.response["Error"]["Code"] == "PreconditionFailed":
        return False
    raise
```

## Conditional write support varies by store

Create-only writes (`If-None-Match: *`) work reliably on this Ceph RGW store
and on AWS S3. Compare-and-swap (`If-Match: <etag>` on `PUT`) is newer and less
portable: AWS added it in 2024, while on this Ceph RGW 19.2 gateway, `If-Match`
on `PUT` returns `412` even when you pass the current ETag. Always test
conditional writes against your target store before relying on them.

## The task

1. Update `read()` to cache `config/app.json`. The first call downloads the
   object and saves both its ETag and body; subsequent calls send `IfNoneMatch`
   and reuse the cached body when the store answers `304`. The starter calls
   `read()` three times.
2. Update `claim()` to perform an atomic create-only write on
   `locks/nightly-report.lock`. Return `True` if this worker created the lock,
   and `False` if the store refused with `PreconditionFailed`. `worker-a`
   claims first, then `worker-b`.

The checker inspects the requests your program sent and the final body of the
lock object.

## Common traps

- **Checking with `HEAD` before calling `PUT`.** Another writer can slip into
  the gap between the `404` and the `PUT`, and your program will never trigger
  a `412` from the store.
- **Catching every `ClientError` as "already claimed".** Only
  `PreconditionFailed` means another writer won; re-raise `AccessDenied`,
  `503`, and other errors so real failures stay visible.
- **Comparing ETags with a local MD5.** That breaks as soon as an object is
  uploaded via multipart or encrypted with SSE-KMS.
