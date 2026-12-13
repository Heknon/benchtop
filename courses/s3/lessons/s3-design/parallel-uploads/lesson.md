---
title: Parallel uploads
summary: Upload 400 files through a thread pool, with a connection pool sized to match.
kind: code
minutes: 8
stage: happy
sources:
- "target/botocore/config.py#Config"
concepts: [parallelism]
assumes: [Your first object]
runtime: {timeout: 60, env: {MALLOC_ARENA_MAX: "2"}}
s3:
  buckets:
  - name: data
checks:
- id: stored
  type: objects
  title: All 400 pages are stored under `scans/`
  prefix: scans/
  count: 400
  hint: "`list(pool.map(...))` re-raises the first exception a thread hit; a bare `pool.map` without `list` hides it."
- id: parallel
  type: requests
  title: At least 8 uploads are in flight at once
  op: PutObject
  concurrency: {gte: 8}
  label: PutObject
  pass: The uploads overlapped; the request list shows how many were in flight at once.
  hint: The request list shows when each PUT started and ended. One thread sends the next PUT only after the last one finished.
- id: pool
  type: output
  title: The connection pool is never full
  not_contains: Connection pool is full
  fail: 'The log has "Connection pool is full, discarding connection" warnings: more threads than pooled connections.'
  pass: No pool warnings in the log.
  hint: The warning ends with the pool's size. Compare it with the number of threads.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`concurrent.futures.ThreadPoolExecutor(max_workers=16)` and `list(pool.map(upload, range(400)))`."
- One boto3 client can be shared by all threads. Its connection pool is fixed when the client is created.
- "`botocore.config.Config(max_pool_connections=...)` sets the pool's size."
---

A scanning service uploads each archive as one object per page. The loop
that does it sends one PUT, waits for the answer, sends the next. Each
request spends most of its time waiting: on the network, on the gateway
writing the data, on the response. The client's CPU and the store's
capacity sit idle while it waits, so the job's speed is one object per round
trip, however big the store behind it is.

Object stores are built for many requests at once. Uploads to different keys
don't wait for each other, so the fix is to keep several in flight:

```text
1 thread    |--PUT 0--|--PUT 1--|--PUT 2--|--PUT 3--|
4 threads   |--PUT 0--|--PUT 4--|
            |--PUT 1--|--PUT 5--|
            |--PUT 2--|--PUT 6--|
            |--PUT 3--|--PUT 7--|
```

## Threads and connections come in pairs

A single `boto3` client is thread-safe—sharing one across workers is far better
than creating one per thread (which duplicates service models and pools). Each
in-flight request checks out an HTTP connection from the client's **connection
pool**, which defaults to **10** connections (`max_pool_connections=10`).

If you run more threads than pooled connections, nothing crashes, but `urllib3`
opens extra connections and immediately throws them away when each request
finishes:

```text
WARNING urllib3.connectionpool: Connection pool is full, discarding
connection: 127.0.0.1. Connection pool size: 10
```

Every discarded connection forces a fresh TCP (and TLS) handshake later. Even
worse, `urllib3` only prints that warning if logging is enabled, so many
services pay the penalty silently. Always match `max_pool_connections` to your
worker count (for example, `Config(max_pool_connections=16)` for 16 threads).

## Choosing thread count

Use enough concurrency to keep the network busy without overwhelming the
gateway: 8 to 64 in-flight requests per process is typical for small objects
(for large objects, the transfer manager already parallelizes parts). Pushing
past the store's capacity just builds queues and triggers `503 SlowDown`.

(Because this lab's gateway runs on the same host, round trips are sub-millisecond,
so 16 threads cut the starter's ~3.3 s runtime to ~1.5 s. Across a real network
with 20 ms RTT, 400 sequential PUTs take 8+ seconds and 16 threads deliver a
roughly 10× speedup.)

## The task

The starter uploads 400 pages (64 KiB each) sequentially. Upload them using a
`ThreadPoolExecutor` sharing one `boto3` client whose `max_pool_connections` is
at least as large as your worker count.

The checker verifies all 400 pages landed, confirms at least 8 `PutObject`
calls overlapped in flight, and checks stdout for `Connection pool is full`
warnings. Try running with more threads than connections once to see the
warning for yourself.
