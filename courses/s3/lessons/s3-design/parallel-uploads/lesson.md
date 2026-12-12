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

### Threads and connections come in pairs

A boto3 client is safe to share between threads, and sharing one is better
than one per thread (each client loads its service model and keeps its own
pool). Each request in flight needs its own HTTP connection, taken from the
client's **connection pool**. botocore's pool holds **10** connections unless
you set `max_pool_connections` in the client's `Config`.

With more threads than pooled connections, nothing fails. urllib3, the HTTP
library under botocore, opens an extra connection for the request, and when
the request is done it finds the pool full and closes the connection:

```text
WARNING urllib3.connectionpool: Connection pool is full, discarding
connection: 127.0.0.1. Connection pool size: 10
```

Every discarded connection means a new TCP connection (and a new TLS
handshake on a real endpoint) for a later request, which costs a round trip
or two. urllib3 logs this warning only when your program configures logging,
so many programs pay the cost without ever seeing it. Size the pool to the
threads: `Config(max_pool_connections=16)` for 16 threads.

### How many threads

Enough to keep the network busy, and no more than the store is happy to take
from one client. For small objects, 8 to 64 requests in flight per process is
a usual range; for large objects the transfer manager's multipart uploads
already run several parts at once (10 by default). Past a point, more
threads only queue at the gateway, and a gateway that sheds load answers 503
(the next lesson).

On this lab the store is on the same machine, so a round trip takes well
under a millisecond and the gain is modest: the starter's 400 uploads take
about 3.3 s, and 16 threads bring that to between 1.4 and 1.8 s. Over a
network with 20 ms round trips, the same 400 sequential PUTs would take at
least 8 seconds, and 16 threads would cut that by an order of magnitude.

### The task

The starter uploads 400 pages of 64 KiB one at a time. Upload them through a
thread pool, sharing one client whose connection pool is as large as the
thread pool. The program logs to stdout, so pool warnings show up in the
output.

The checker counts the stored pages, reads how many PUTs overlapped in time
in the request list, and reads the log for pool warnings. Try a run with more
threads than connections first, to see the warning.
