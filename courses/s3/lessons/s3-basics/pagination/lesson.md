---
title: Every page of a listing
summary: A listing returns at most 1,000 keys per request. Total the size of 2,500 objects by reading every page.
kind: code
minutes: 7
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#ListObjectsV2Output"
- "target/botocore/data/s3/service-2.json#ListObjectsV2"
concepts: [list-pagination, prefixes-delimiters]
assumes: [Keys, prefixes and the folder illusion]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
    objects:
    - generate:
        count: 2500
        key: "logs/2026-12-01/req-{i:05d}.log"
        body: "request {i:05d} {pad}\n"
        vars:
          pad: ["", "GET /docs/q3.pdf 200", "PUT /docs/new.docx 200", "GET /docs/missing.pdf 404", "POST /uploads?uploads 200 multipart", "GET /thumbs/a.png 304", "DELETE /tmp/x 204"]
    - generate:
        count: 150
        key: "logs/2026-12-02/req-{i:05d}.log"
        body: "request {i:05d} {pad}\n"
        vars:
          pad: ["", "GET /docs/q3.pdf 200", "PUT /docs/new.docx 200", "GET /docs/missing.pdf 404", "POST /uploads?uploads 200 multipart", "GET /thumbs/a.png 304", "DELETE /tmp/x 204"]
checks:
- id: count
  type: output
  title: The program counted all 2,500 objects under `logs/2026-12-01/`
  number: {regex: "objects=([\\d,]+)", value: 2500}
  pass: "objects=2500: every object under the prefix was counted."
  hint: "If the count is a round number, look at `IsTruncated` in the response."
- id: total
  type: output
  title: "The printed total size is the store's: 87,480 bytes"
  number: {regex: "total_bytes=([\\d,]+)", value: 87480}
  pass: total_bytes=87480 matches the sizes the store holds under `logs/2026-12-01/`.
  hint: Sum `Size` over every object of every page, and only under `logs/2026-12-01/`.
- id: pages
  type: requests
  title: The program read the listing page by page
  op: ListObjectsV2
  status: 200
  count: {min: 3}
  label: ListObjectsV2
  pass: The request list recorded one ListObjectsV2 request per page of 1,000 keys.
  hint: Each response carries a `NextContinuationToken` while there is more to read.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "A response with `IsTruncated: true` means there are more pages after this one."
- "Pass the previous response's `NextContinuationToken` back as `ContinuationToken` to fetch the next page."
- "`s3.get_paginator('list_objects_v2').paginate(Bucket=..., Prefix=...)` handles the token loop for you and yields one response per page."
---

A nightly job totals the size of yesterday's request logs. It runs cleanly for
a year. Then traffic grows, and the reported count suddenly flattens out at
exactly 1,000 objects every single night—with no errors and no warnings.

The bug is silent because `ListObjectsV2` never returns more than 1,000 keys in
a single response. Code that reads only the first response keeps working, it
just silently ignores everything past key 1,000.

## How pagination works

`ListObjectsV2` caps every response at **1,000** entries. Passing a larger
`MaxKeys` (like `MaxKeys=5000`) is clamped back to 1,000; `MaxKeys` can only
shrink a page, never grow it. Instead, each response tells you whether more
pages remain:

| Field | Meaning |
|---|---|
| `Contents` | up to 1,000 objects, each with `Key`, `Size`, `ETag`, `LastModified`, and `StorageClass` |
| `KeyCount` | number of entries in *this* page (objects plus common prefixes) |
| `IsTruncated` | `True` when more entries follow |
| `NextContinuationToken` | opaque cursor to pass back as `ContinuationToken` on the next request |

Keys are returned in UTF-8 byte order, and each page picks up right where the
previous page stopped. Reading an entire prefix means looping until
`IsTruncated` is `False`:

```python
kw = {"Bucket": bucket, "Prefix": prefix}
while True:
    r = s3.list_objects_v2(**kw)
    for obj in r.get("Contents", []):
        total += obj["Size"]
    if not r["IsTruncated"]:
        break
    kw["ContinuationToken"] = r["NextContinuationToken"]
```

In practice, you rarely need to write that loop by hand. `boto3` provides a
**paginator** that manages the continuation token and yields one response dict
per page:

```python
paginator = s3.get_paginator("list_objects_v2")
for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
    for obj in page.get("Contents", []):
        total += obj["Size"]
```

Always use `page.get("Contents", [])` rather than `page["Contents"]`: when a
prefix matches zero objects, S3 omits the `Contents` key completely, so direct
indexing raises `KeyError`.

## What a full listing costs

Every page is a separate HTTP request, and object stores bill and rate-limit by
request count. Listing 3,000 keys takes 3–4 sequential requests (a few hundred
milliseconds on this lab), because each request needs the previous page's
continuation token before it can start.

For a nightly batch job over one day's prefix, that is fine. For a bucket with
10 million objects, a full listing means 10,000 serial requests—far too slow
and expensive to run on an interactive request path.

## The task

The bucket contains 2,500 request logs under `logs/2026-12-01/` and 150 under
`logs/2026-12-02/`. The starter only reads the first page of
`logs/2026-12-01/`. Update it to read every page under that prefix and print
the total in the same `objects=... total_bytes=...` format.

The checker compares your totals against what the store holds and verifies in
the request list that your program fetched multiple pages.

## Common traps

- **Reading only one response.** Once a prefix crosses 1,000 objects, the
  result stays plausible but quietly stops growing.
- **Stopping when `KeyCount < 1000`.** A store is allowed to return fewer than
  1,000 entries on an intermediate page and still set `IsTruncated: True`.
  Always check `IsTruncated` (or use a paginator).
- **Forgetting the prefix when rewriting the loop.** Dropping `Prefix` pulls in
  `logs/2026-12-02/` and throws off both the count and the byte total.
