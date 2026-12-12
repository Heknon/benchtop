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

A test suite leaves temporary export files under `tmp/exports/`, and a nightly
cleanup job removes them one object per request. Deleting 2,300 objects takes
2,300 round trips, hitting rate limits on a busy store before the job finishes.
Worse, someone changed the prefix to `tmp/exports` without the trailing slash,
and the next night the finished exports in `tmp/exports-final/` vanished too.

## Deleting is quiet and idempotent

`DeleteObject` removes a single key and returns **204 No Content** whether the
key existed or not. That idempotency makes deletes safe to retry, but it also
means a typo in a key name fails silently without raising an error. And because
S3 has no folders, there is no "delete folder" API: to empty a prefix, you list
its keys and delete them.

In a versioned bucket, a plain delete hides the object behind a delete marker
rather than freeing its bytes. This bucket is not versioned, so deleted objects
are permanently removed.

## Batching with `DeleteObjects`

`DeleteObjects` accepts up to **1,000 keys** in a single `POST` request
(sending 1,001 keys fails with `400`). Because a `ListObjectsV2` page also caps
out at 1,000 keys, the two APIs fit together cleanly—delete each page as you
read it:

```python
paginator = s3.get_paginator("list_objects_v2")
for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
    batch = [{"Key": o["Key"]} for o in page.get("Contents", [])]
    if not batch:
        continue
    r = s3.delete_objects(Bucket=bucket, Delete={"Objects": batch, "Quiet": True})
    for err in r.get("Errors", []):
        print(err["Key"], err["Code"])
```

The speedup is dramatic: in this lab, 2,320 single `DeleteObject` calls take
about 18 seconds, whereas three batched `DeleteObjects` calls finish in under
3 seconds.

Deleting while paginating is safe because each continuation token resumes from
the last key returned rather than a numeric offset, so removing keys behind the
cursor never skips entries ahead of it.

## Watch out for HTTP 200 partial failures

A `DeleteObjects` request returns **HTTP 200 even when some keys could not be
deleted** (for example, if your policy denies deleting one of the keys). Those
failures are reported inside `r.get("Errors", [])`, not raised as exceptions.
Always check `Errors`; otherwise a cleanup job reports success while silently
leaving data behind.

Passing `"Quiet": True` tells the store to omit the list of successfully
deleted keys and return only failures, keeping responses small. As with
`DeleteObject`, asking to delete a key that does not exist counts as success.

## The task

The bucket holds 2,300 objects under `tmp/exports/`, 20 under
`tmp/exports-final/`, and 10 under `reports/`. Fix the starter so that it
empties `tmp/exports/` using `DeleteObjects` batches, leaves every other prefix
untouched, and prints any key the store could not delete.

The checker inspects what remains in the bucket and verifies your delete
requests in the request list.

## Common traps

- **Dropping the trailing slash on the prefix.** `tmp/exports` matches
  `tmp/exports-final/` as well as `tmp/exports/`.
- **Deleting only the first listing page.** The first 1,000 keys vanish, 1,300
  stay behind, and the script exits cleanly.
- **Ignoring `r.get("Errors", [])`.** HTTP 200 from `DeleteObjects` does not
  guarantee every key in the batch was deleted.
