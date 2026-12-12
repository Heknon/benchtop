---
title: Retrying 503 SlowDown
summary: A loader that gives up at the first 503 loses data; configure retries with backoff so every object lands.
kind: code
minutes: 8
stage: failure
sources:
- "target/botocore/retries/standard.py#RetryPolicy"
- "target/botocore/data/_retry.json"
- "target/botocore/config.py#Config"
concepts: [retries-backoff]
assumes: [Your first object]
runtime: {timeout: 90}
s3:
  buckets:
  - name: data
  tap: {slowdown: 0.25, seed: 11}
checks:
- id: all-stored
  type: objects
  title: All 80 records are stored under `records/`
  prefix: records/
  count: 80
  hint: Each failed PutObject is a record lost. Count what your program reports as failed.
- id: throttled
  type: requests
  title: The gateway answered 503 SlowDown to some of your requests (it was meant to)
  op: PutObject
  status: 503
  count: {min: 5}
  label: PutObject answered 503
- id: retried
  type: requests
  title: Requests answered 503 were sent again
  retries: {min: 5}
  hint: botocore retries throttling errors when the configuration allows more than one attempt in total.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`Config(retries={'total_max_attempts': 1})` means one attempt in total: no retries at all."
- "`Config(retries={'mode': 'standard', 'total_max_attempts': 10})`: up to 10 attempts, with exponential backoff and jitter between them."
- "`mode: 'adaptive'` also slows the client down when it sees throttling; the throughput lesson in s3-design uses it."
---

Object stores protect themselves under load. When a gateway (or one index
shard behind it) has more work than it can take, it answers some requests with
**503 Slow Down** and expects the client to try again a little later. AWS S3
does this per prefix when request rates jump; Ceph RGW and StorageGRID do it
when rate limits or queues are full. It is normal operation, not an outage.

The client's half of the contract is to **retry with backoff**: wait, try
again, wait longer. botocore does this for you, according to its retry
configuration:

| Mode | What it does |
|---|---|
| `legacy` (the default in boto3) | up to 5 attempts; retries throttling and some 5xx errors |
| `standard` | up to `max_attempts` attempts with exponential backoff and jitter; a quota stops retry storms |
| `adaptive` | `standard` plus a client-side rate limiter that slows down while throttled |

Two settings name the limit, and they count differently. In botocore's
`Config`, **`total_max_attempts`** counts every attempt, the first included:
`1` means never retry. **`max_attempts`** in the same dict counts *retries after
the first attempt*: `1` means one retry. (In the config file and the
`AWS_MAX_ATTEMPTS` variable, `max_attempts` means total attempts again.) This
lesson's loader was set to `total_max_attempts: 1` by someone who wanted errors
to surface quickly in tests.

### What the lab does

For this run, the request recorder in front of the store answers a quarter of
your requests with a real `503 SlowDown` (same status, same XML error body, a
`Retry-After` header), the way an overloaded gateway does. The checks count the
503s, and see whether each one was followed by the same request again.

### The task

The starter loads 80 records and counts failures. With retries disabled,
about a quarter of them are lost (25 of 80 in our runs). Fix the client configuration so every record
lands: retry throttling with backoff. Don't write your own retry loop around
`put_object`: the SDK's retry handler already knows which errors are safe to
retry and how to back off.

Watch the request list after your run: each `503` row should be followed by
the same key again a few milliseconds later, then a little later if it failed
again.
