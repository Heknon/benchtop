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
week, so nearly every download is the same bytes again: wasted bandwidth and
latency. And two copies of a nightly job start at the same moment and both
write `locks/nightly-report.lock`; the second write silently replaces the
first, and both jobs believe they own the report. Both problems are solved by
the same tool: a request that carries a **condition** the store checks
before doing anything.

### The ETag

Every object has an **ETag**, a quoted string the store returns on every GET,
HEAD and PUT. It changes when the content changes and stays the same when it
doesn't. For an object uploaded in one PUT without server-side encryption it
is the MD5 of the bytes: measured here, `"bb6cb5c68df4652941caf652a366f2d8"`
for `{"a":1}`, equal to `md5(b'{"a":1}')`. For a multipart upload it is not:
it looks like `"daebcb5e72f14b690c18018c9f92af05-2"`, a hash of the parts' hashes
and the number of parts. On AWS, objects encrypted with SSE-KMS also get an
ETag that is not their MD5.

So treat the ETag as an opaque version identifier: compare it with another
ETag, never with a checksum you computed. Comparing it with a local MD5 is the
classic bug that starts failing the day uploads switch to multipart.

### Conditions

| Header | On GET or HEAD | On PUT |
|---|---|---|
| `If-None-Match: <etag>` | send the body only if the ETag differs, else **304 Not Modified** | |
| `If-None-Match: *` | | write only if **no object** exists under the key, else **412** |
| `If-Match: <etag>` | send the body only if the ETag is this one, else **412** | write only if the current ETag is this one (compare-and-swap) |

boto3 exposes them as parameters: `IfNoneMatch=`, `IfMatch=`. A 304 is not an
error in HTTP, but boto3 raises `ClientError` for it, with the code `"304"`:

```python
try:
    r = s3.get_object(Bucket=bucket, Key=key, IfNoneMatch=etag)
except ClientError as e:
    if e.response["ResponseMetadata"]["HTTPStatusCode"] == 304:
        ...  # unchanged: use what you have
```

A 304 carries no body, so revalidating a large object costs one round trip
and a few hundred bytes.

### Conditional writes differ between stores

`If-None-Match: *` on PUT turns a write into **create only**: of two writers,
exactly one succeeds, and the store decides atomically. There is no window
between "check" and "write" for the other writer to slip into.

Compare-and-swap with `If-Match` on PUT is newer and less portable. AWS added
conditional writes in 2024. On this store, Ceph RGW 19.2, `If-Match` on PUT
answered **412 every time**, with the current ETag as well as with a stale
one, while `If-None-Match: *` worked (`docs/evidence/semantics.out`). Before
you build on a conditional write, test it on the store you run on: a feature
that always refuses is as broken as one that always accepts.

### The task

1. Make `read()` a cached reader. The first call downloads
   `config/app.json` and keeps the ETag and body; later calls send the ETag
   back and use the cached body when the store answers 304. The program reads
   three times.
2. Make `claim()` a create-only write of `locks/nightly-report.lock`: it
   returns `True` if this worker created the lock, and `False` if the store
   refused because the lock already exists. `worker-a` claims first, then
   `worker-b`.

The checker reads the requests your program made, and the lock's body.

### Common traps

- **Checking with HEAD, then writing.** Between the 404 and the PUT another
  writer can create the object, and your PUT replaces it. In this run the two
  calls are sequential, so the check sees no 412 from the store.
- **Catching every `ClientError` as "already claimed".** Only
  `PreconditionFailed` means another writer won; an `AccessDenied` or a 503
  means you don't know.
- **Comparing the ETag with your own MD5.** It holds for small single-part
  uploads and fails for multipart ones.
