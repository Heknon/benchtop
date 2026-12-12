---
title: Throttled at scale
summary: A bulk loader that retries is not enough when the gateway sheds load; make the whole client slow down.
kind: code
minutes: 8
stage: failure
sources:
- "target/botocore/retries/adaptive.py#ClientRateLimiter"
- "target/botocore/retries/throttling.py#CubicCalculator"
- "target/botocore/retries/standard.py#ExponentialBackoff"
concepts: [retries-backoff, parallelism, key-design]
assumes: [Parallel uploads, Retrying 503 SlowDown]
runtime: {timeout: 90, env: {MALLOC_ARENA_MAX: "2"}}
s3:
  buckets:
  - name: data
  tap: {slowdown_over: 8}
checks:
- id: stored
  type: objects
  title: All 600 records are stored
  prefix: records/
  count: 600
  hint: A record is lost when its last attempt is answered 503. More attempts help, but the cause is how hard the loader pushes.
- id: share
  type: requests
  title: Fewer than one answer in five is 503 SlowDown
  op: PutObject
  status: 503
  count: {max: 149}
  label: throttled (503)
  hint: 600 successful PUTs and fewer than 150 answered 503 keeps the share under a fifth. Backing off one request at a time leaves the other threads pushing.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- Retry backoff is per request. Each of the 64 threads waits only for its own failed request, then they all come back.
- "botocore has a retry mode whose client-wide rate limiter lowers the send rate when it sees throttling: look at the `mode` values."
- "Or bound the pressure yourself: the request list shows how many PUTs were in flight when the 503s started."
---

The previous lessons made a loader retry 503 SlowDown and run many uploads
at once. Put the two together at scale and a new failure appears: 64 threads
push, the gateway sheds load, every thread backs off on its own, and they all
come back at once. Retries keep each request alive; they don't make the
client send less. Run the starter and look at the request list: hundreds of
503 rows, and a few records lost when their last attempt was refused too.

### Why stores throttle, and where

A 503 SlowDown says "this part of the store has more requests than it can
take right now". Which part differs by store:

- **AWS S3** scales request capacity per key prefix (its documentation gives
  at least 3,500 writes and 5,500 reads per second per prefix) and throttles a
  prefix whose load jumps faster than it splits. Keys that all start with the
  same date or counter put all the load on one prefix; spreading writes
  across prefixes spreads it.
- **Ceph RGW** places keys on bucket index shards by a hash of the key, so a
  common prefix does not concentrate load on one shard. It throttles when an
  operator sets rate limits, and gateways or load balancers in front of it
  may shed load too.
- **StorageGRID** and other stores have their own limits; whatever sends it,
  a 503 means the same thing to your client.

This lab's request recorder plays the overloaded gateway: it answers 503
SlowDown whenever your client has more than a fixed number of requests in
flight at once.

### Backoff per request, rate per client

botocore's `standard` mode retries a throttled request after
`rand(0, 1) * min(2^attempt, 20)` seconds. That spreads one request's
attempts out, but 64 threads each doing it still send 64 requests the moment
their timers fire. Two things reduce the pressure itself:

| Approach | How |
|---|---|
| `adaptive` retry mode | `standard` plus a token bucket shared by every thread using the client: each throttling error lowers the allowed send rate (to 70% of the rate measured, then a cubic curve back up), each success raises it |
| fewer requests in flight | a smaller thread pool (or a semaphore around calls), sized from what the store accepts |

Adaptive mode needs no knowledge of the limit, but it learns by being
throttled and then probes upward again, so it gives up some throughput: on
this lab it loaded the 600 records in 9 to 45 seconds, against about 2
seconds for a pool sized below the limit. A known, stable limit is better
met with a bounded pool; an unknown or shifting one, with adaptive mode.
Both together are common.

### The task

The starter loads 600 records with 64 threads and `standard` retries,
three attempts each. It lost records on every run measured for this lesson
(5 in the best run, 447 in the worst, when botocore's retry quota ran out
and it stopped retrying), and 25% to 80% of all answers were 503. Change the
loader so that every record is stored and fewer than one answer in five is a 503.
