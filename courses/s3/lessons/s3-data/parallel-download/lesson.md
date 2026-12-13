---
title: Parallel ranged downloads
summary: Download a 32 MiB object as eight ranges fetched at once, put them back in order, and verify the result.
kind: code
minutes: 8
stage: options
sources:
- "target/botocore/data/s3/service-2.json#Range"
- "target/botocore/config.py#Config"
concepts: [ranged-gets, parallelism]
assumes: [Reading part of an object]
runtime: {timeout: 60}
s3:
  buckets:
  - name: data
    objects:
    - key: video/launch-keynote.mp4
      size: 33554432
      content_type: video/mp4
      metadata: {sha256: 8b99923c96fdfa12e1eb7b38d64584ae347552211b5604831d0a860d65e57419}
checks:
- id: hash
  type: output
  title: The SHA-256 of the reassembled file is printed and matches the object's
  regex: '8b99923c96fdfa12e1eb7b38d64584ae347552211b5604831d0a860d65e57419'
  fail: No line of output carries the object's SHA-256. If every range arrived, check the order they were put back in.
  hint: The expected hash is in the object's user metadata, `sha256`.
- id: ranges
  type: requests
  title: The object came down in at least eight ranged GETs
  op: GetObject
  ranged: true
  status: 206
  count: {min: 8}
  label: ranged GetObject
  hint: 32 MiB in 4 MiB ranges is eight ranges.
- id: parallel
  type: requests
  title: At least four ranges were in flight at once
  op: GetObject
  ranged: true
  concurrency: {gte: 4}
  label: ranged GetObject
  hint: Requests made one after another in a loop never overlap, however small they are.
- id: no-full
  type: requests
  title: No GET downloaded the whole object
  op: GetObject
  ranged: false
  count: {max: 0}
  label: GetObject without a Range
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Build the list of `(start, end)` pairs first: `range(0, size, CHUNK)`, with `end = min(start + CHUNK, size) - 1`."
- "`ThreadPoolExecutor.map` runs a function over a list in threads and returns results in the list's order."
- "A boto3 client is safe to share between threads; give it `Config(max_pool_connections=...)` at least as large as your thread count."
---

A video worker downloads 32 MiB clips from a remote bucket, and even on a
gigabit link each download crawls. The bottleneck is not your bandwidth—it is
that a single `GetObject` runs over a single TCP connection, capped by TCP
window scaling, round-trip latency, or the gateway's per-connection throughput.

HTTP `Range` requests let you split one large download across several TCP
connections in parallel and stitch the slices back together. This is the exact
technique used by `aws s3 cp`, `boto3`'s `download_file`, and download
accelerators:

```text
1. HEAD object -> ContentLength = 33,554,432 bytes (32 MiB)

2. Eight ranged GETs in flight concurrently:
   ├ bytes=0-4194303          ─┐
   ├ bytes=4194304-8388607     │  ThreadPoolExecutor
   ├ ...                       │  fetching in parallel
   └ bytes=29360128-33554431  ─┘
             │
3. Copy each slice into buf[start:end + 1] and verify SHA-256
```

```python
from concurrent.futures import ThreadPoolExecutor

head = s3.head_object(Bucket=bucket, Key=key)
size = head["ContentLength"]
buf = bytearray(size)

with ThreadPoolExecutor(max_workers=8) as pool:
    for (start, end), data in zip(ranges, pool.map(fetch, ranges)):
        buf[start:end + 1] = data
```

## Four details to get right

- **Reassembly order.** Parallel requests finish in unpredictable order. Place
  each chunk at its exact `(start, end)` offset—or use `pool.map`, which yields
  results in input order. Swapping two chunks produces a file with the right
  byte count and silently corrupted content.
- **Connection pool size.** Sharing one `boto3` client across threads is safe,
  but its default pool holds only 10 connections (`max_pool_connections=10`).
  If you spawn more workers than pooled connections, threads queue and
  `urllib3` logs `Connection pool is full, discarding connection`.
- **Integrity verification.** Splitting and reassembling bytes introduces more
  chances for off-by-one bugs. Do not rely on the ETag to verify the result
  (multipart objects do not use a plain MD5 ETag). Instead, compare the
  reassembled bytes against a hash stored in user metadata—here,
  `head["Metadata"]["sha256"]`.
- **Memory.** A 32 MiB `bytearray` fits comfortably in RAM. For multi-gigabyte
  objects, write each slice directly to its offset on disk (`f.seek(start);
  f.write(data)`) instead of buffering in memory.

> [!NOTE]
> Speedup depends on where the bottleneck lives. In this lab, your script and
> Ceph RGW run on the same host, so one GET (~90–140 ms) and eight parallel
> ranges (~120–140 ms) take roughly the same time. Across a real network or
> WAN where per-connection latency dominates, parallel ranges are dramatically
> faster. Always measure on your actual network path before tuning.

## The task

The starter downloads `video/launch-keynote.mp4` (32 MiB) in one `GetObject`.
Change it to fetch the file in `CHUNK`-sized (4 MiB) ranges across `WORKERS`
(8) concurrent threads, reassemble the bytes in order, and print both the
computed SHA-256 and whether it matches the object's `sha256` metadata.

The checks look for the matching SHA-256 in your output, count your ranged
`GetObject` calls, and verify that at least four ran concurrently.
