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
  pass: The tap saw one ListObjectsV2 request per page of 1,000 keys.
  hint: Each response carries a `NextContinuationToken` while there is more to read.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "A response with `IsTruncated: true` is one page of several."
- "Send the response's `NextContinuationToken` back as `ContinuationToken` to get the next page."
- "`s3.get_paginator('list_objects_v2').paginate(Bucket=..., Prefix=...)` yields one response per page."
---

A nightly job totals the size of yesterday's request logs. It ran fine for a
year. Then traffic grew, and the number it reports stopped growing: it now
says 1,000 objects every single night. No error, no warning. The job reads
the first response of the listing, and a listing never returns more than
1,000 keys in one response.

### A listing is paged

`ListObjectsV2` returns at most **1,000** keys per request. The `MaxKeys`
parameter can lower that, never raise it: in the lab's evidence run,
`MaxKeys=5000` still returned 1,000. Every response tells you whether there
is more:

| Field | Meaning |
|---|---|
| `Contents` | up to 1,000 objects: `Key`, `Size`, `ETag`, `LastModified`, `StorageClass` |
| `KeyCount` | entries in *this* response (keys plus common prefixes) |
| `IsTruncated` | `true` when more entries follow |
| `NextContinuationToken` | send it back as `ContinuationToken` for the next page |

Pages are sorted by key in UTF-8 byte order, and each page continues where
the last one stopped. Reading them all is a loop that ends when `IsTruncated`
is false:

```python
kw = {"Bucket": bucket, "Prefix": prefix}
while True:
    r = s3.list_objects_v2(**kw)
    for obj in r.get("Contents", []):
        ...
    if not r["IsTruncated"]:
        break
    kw["ContinuationToken"] = r["NextContinuationToken"]
```

boto3 has this loop built in as a **paginator**, which yields one response
per page:

```python
for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
    ...
```

Note `r.get("Contents", [])`: a page with no objects has no `Contents` key at
all, so `r["Contents"]` raises `KeyError` on an empty prefix.

### What a full listing costs

Each page is a request, and requests are what object stores bill and
rate-limit. The lab's evidence run listed 3,001 keys in 4 pages in 0.31 s, and
a prefix of 100 keys in 0.05 s. A bucket of 10 million objects is 10,000
requests, one after another, because each page needs the previous page's
token. Listing is fine for a nightly job over one prefix; it is the wrong tool
for "find this object" on every request (the design pack comes back to this).

### The task

The bucket holds 2,500 request logs under `logs/2026-12-01/` and 150 under
`logs/2026-12-02/`. The starter totals `logs/2026-12-01/` from the first
response only. Make it read every page, and print the count and total in the
same `objects=... total_bytes=...` form.

The checker compares your numbers with the sizes stored, and counts your
listing requests in the tap.

### Common traps

- **One request, no loop.** The result is plausible and wrong, and nothing
  fails.
- **Looping on `KeyCount == 1000`.** A page can hold fewer entries than the
  maximum and still be followed by another; `IsTruncated` is what says so.
- **Dropping the prefix while fixing the loop.** The total then includes
  `logs/2026-12-02/`.
