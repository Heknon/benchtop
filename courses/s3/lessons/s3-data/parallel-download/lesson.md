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

One GET of a large object runs over one TCP connection, and one connection
rarely uses the whole path between you and the store: its window, the
latency, or the server's per-connection throughput caps it. Downloading a
32 MiB object that way takes as long as one connection takes.

Ranges let you split the object and fetch the pieces over several
connections at once, then put them back together. It is what `aws s3 cp`,
`download_file` and most download accelerators do:

```text
object: 32 MiB
├ bytes=0-4194303         ─┐
├ bytes=4194304-8388607    │  eight GETs,
├ ...                      │  several in flight
└ bytes=29360128-33554431 ─┘  at the same time
          │
   written back at their offsets, in order
```

```python
from concurrent.futures import ThreadPoolExecutor

with ThreadPoolExecutor(max_workers=8) as pool:
    for (start, end), data in zip(ranges, pool.map(fetch, ranges)):
        buf[start:end + 1] = data
```

### What to get right

- **Order.** Ranges finish in any order. Put each one back at its own offset
  (or use `pool.map`, which returns results in the order of its input). A file
  with two ranges swapped is the right size and wrong.
- **Connections.** Threads share one boto3 client, which is safe, but the
  client has a connection pool of 10 by default (`max_pool_connections`).
  More threads than connections queue for a connection, and urllib3 logs
  `Connection pool is full, discarding connection`.
- **Verify.** Many pieces mean many chances to get one wrong. The ETag cannot
  check the result: for a multipart object it is not the MD5 of the content. A
  hash stored when the object was written can. This object carries its SHA-256
  in its user metadata (`x-amz-meta-sha256`), which `head_object` returns in
  `Metadata`.
- **Memory.** Here the pieces are assembled in a 32 MiB buffer. For larger
  objects, write each range to its offset in a file opened once
  (`f.seek(start); f.write(data)`) instead.

How much faster it is depends on where the limit is. On this lab the store
and your program share one machine, and there is no gain: one GET of the
32 MiB object took 90 to 140 ms, eight parallel ranges 120 to 140 ms. Across a
WAN to a remote store, where one connection is limited by latency, several
connections are usually much faster than one. Measure on your own path before
picking a number.

### The task

The starter reads `video/launch-keynote.mp4` (32 MiB) with one GET. Download
it instead in `CHUNK`-sized ranges (4 MiB), `WORKERS` (8) at a time, reassemble
the file, and print its SHA-256 and whether it matches the `sha256` metadata.

The checks look for the hash in your output, count the ranged GETs, and
measure how many overlapped in time.
