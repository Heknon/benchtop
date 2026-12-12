---
title: Deleting many objects
summary: Empty one prefix of 2,300 objects in a few batched requests, and leave its neighbours alone.
kind: code
minutes: 6
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#DeleteObjects"
- "target/botocore/data/s3/service-2.json#DeleteObject"
concepts: [delete-semantics]
assumes: [Keys, prefixes and the folder illusion]
runtime: {timeout: 60}
s3:
  buckets:
  - name: data
    objects:
    - generate: {count: 2300, key: "tmp/exports/part-{i:05d}.csv", body: "id,value\n{i},{n}\n"}
    - generate: {count: 20, key: "tmp/exports-final/2026-11-{n:02d}.csv", body: "final export {n}\n"}
    - generate: {count: 10, key: "reports/2026-{n:02d}.csv", body: "report {n}\n"}
checks:
- id: empty
  type: objects
  title: "`tmp/exports/` is empty"
  prefix: tmp/exports/
  count: 0
  pass: "All 2,300 objects under `tmp/exports/` are gone."
  hint: A listing page holds at most 1,000 keys. One page deleted leaves the rest.
- id: neighbour
  type: objects
  title: "The 20 objects under `tmp/exports-final/` are untouched"
  prefix: tmp/exports-final/
  count: 20
  pass: "`tmp/exports-final/` still holds its 20 objects."
  hint: "`tmp/exports` (no slash) is also the start of `tmp/exports-final/...`."
- id: others
  type: objects
  title: Nothing outside `tmp/exports/` was deleted
  count: 30
  pass: The bucket holds exactly the 30 objects outside `tmp/exports/`.
- id: batched
  type: requests
  title: The objects were deleted in batches of up to 1,000 keys
  op: DeleteObjects
  status: 200
  count: {min: 1, max: 3}
  label: DeleteObjects
  pass: "2,300 objects took at most 3 DeleteObjects requests."
  hint: One DeleteObjects request takes up to 1,000 keys; 1,001 is refused.
- id: no-singles
  type: requests
  title: No object was deleted with its own request
  op: DeleteObject
  count: {max: 0}
  label: single-object DeleteObject
  pass: No single-object DeleteObject requests.
  hint: Every DeleteObject is a round trip. 2,300 of them take seconds and count against request rates.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`s3.delete_objects(Bucket=bucket, Delete={'Objects': [{'Key': k} for k in keys]})`."
- "A listing page and a delete batch have the same maximum: delete each page as you read it."
- "The response's `Errors` list holds the keys that could not be deleted; the request itself still answers 200."
---

A test suite leaves export files under `tmp/exports/`, and a cleanup job
removes them each night. It deletes one object per request: 2,300 objects are
2,300 round trips, and on a busy store the job runs into rate limits before it
finishes. Worse, someone changed its prefix to `tmp/exports` "to match the
other jobs", and the next night the finished exports in `tmp/exports-final/`
disappeared too.

### DELETE is quiet

`DeleteObject` removes one key. It answers **204** whether or not the key
existed: measured here, a DELETE of a key that was never written answered 204.
That makes deletes idempotent, which is what you want for retries, and it
means a typo in a key fails silently. There is no "delete folder" either: to
empty a prefix you list it and delete every key you find.

In a versioned bucket a DELETE does not remove data; it adds a delete marker
(the versioning pack covers that). This bucket is not versioned: a deleted
object is gone.

### DeleteObjects: up to 1,000 keys per request

`DeleteObjects` (a POST with the `delete` subresource) takes a list of up to
**1,000 keys** and deletes them in one request. In the evidence run, a list of
1,001 keys was refused with `400`. That limit matches a listing page, so the
natural loop deletes each page as it reads it:

```python
for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
    keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
    if keys:
        r = s3.delete_objects(Bucket=bucket, Delete={"Objects": keys, "Quiet": True})
```

In this lab, the starter's 2,320 single deletes ran for about 18 s; three
`DeleteObjects` requests of up to 1,000 keys took about 0.5 s each, and the
whole program under 3 s.

The request answers **200 even when some keys failed**. Each failure (for
instance `AccessDenied` on a key your policy does not cover) is listed in the
response's `Errors`, so read it: a cleanup that ignores `Errors` reports
success and leaves data behind. With `Quiet: True` the response lists only the
failures; without it, it also lists every key deleted. Keys that don't exist
count as deleted, as with a single DELETE: the evidence run asked to delete
`ghost`, a key never written, and got it back under `Deleted`.

Deleting while you list is safe here: each page continues from the last key
returned, not from a position, so removing keys behind the cursor does not
skip any.

### The task

The bucket holds 2,300 objects under `tmp/exports/`, 20 under
`tmp/exports-final/` and 10 under `reports/`. Fix the starter so that it
empties `tmp/exports/` with `DeleteObjects` batches, deletes nothing else, and
prints any key the store could not delete.

The checker lists what is left, and counts your delete requests in the tap.

### Common traps

- **The prefix without its trailing slash.** A prefix is a string match;
  `tmp/exports` deletes `tmp/exports-final/` as well.
- **Deleting only the first page.** 1,000 objects disappear, 1,300 stay, and
  the job reports success.
- **Ignoring `Errors`.** A 200 from `DeleteObjects` does not mean every key
  was deleted.
