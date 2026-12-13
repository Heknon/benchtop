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

You already know how to retry `503 SlowDown` and how to upload in parallel. Put
both together at high concurrency and a new failure emerges: 64 threads push
simultaneously, the gateway starts shedding load with 503s, each thread backs
off independently, and the entire herd slams right back into the gateway.
Per-request retries keep individual requests alive, but they do not reduce the
client's total pressure.

Run the starter and inspect the request list: hundreds of `503` responses, and
dropped records once `botocore`'s retry quota runs dry.

## Why per-request backoff is not enough

In `standard` retry mode, each thread sleeps `rand(0, 1) * min(2^attempt, 20)`
seconds only for *its own* failed request—while the other 63 threads keep firing
at full speed:

```text
standard (per-request):   64 threads -> 503 storm -> each retries -> 503 storm
adaptive / bounded pool:  client caps send rate   -> gateway stays below limit
```

This lab's request recorder simulates an overloaded gateway by returning
`503 SlowDown` whenever your client exceeds a fixed number of concurrent
in-flight requests. Two approaches fix the root cause by lowering client-wide
pressure:

| Approach | How it works | When to use |
|---|---|---|
| `adaptive` retry mode | `standard` plus a shared client-wide token bucket: every 503 cuts the allowed send rate to 70%, then probes back up along a cubic curve as successes return | when the store's limit is unknown or shifts over time |
| Bounded concurrency | cap threads (or wrap calls in a semaphore) below the store's concurrency threshold | when you know the gateway's steady limit (faster: ~2 s vs. 9–45 s for `adaptive` here) |

In production, teams often combine both: a sensible concurrency cap *and*
`adaptive` retries so the client slows down gracefully if the store ever gets
busy.

## The task

The starter runs 64 threads with `standard` retries and 3 attempts, losing
records and seeing 25%–80% `503 SlowDown` responses. Update the loader so that
**all 600 records** land under `records/` and **fewer than 1 in 5** requests
(at most 149) receives a `503`.
