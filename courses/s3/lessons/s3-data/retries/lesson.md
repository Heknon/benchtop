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
- "`mode: 'adaptive'` also slows the client down automatically whenever it sees throttling."
---

A batch loader writes 80 records to S3 and reports 25 failures—nearly a third
of the dataset silently dropped. The gateway did not crash; it answered
**503 SlowDown** to shed excess load, expecting the client to wait briefly and
try again. Someone had disabled retries (`total_max_attempts: 1`) to make unit
tests fail faster, so the loader gave up on the very first 503.

## 503 SlowDown is normal load shedding

Every object store protects itself when request rates spike: AWS S3 throttles
per prefix, and Ceph RGW and StorageGRID throttle when queues or rate limits
fill. A `503 SlowDown` is not an outage—it is an instruction to back off and
retry.

`botocore` handles retryable errors (`503 SlowDown`, `500 InternalError`,
connection resets) automatically when configured with a `Config(retries=...)`
object:

```python
from botocore.config import Config
import boto3

s3 = boto3.client(
    "s3",
    config=Config(retries={"mode": "standard", "total_max_attempts": 10}),
)
```

| Mode | Behavior |
|---|---|
| `legacy` (boto3 default) | up to 5 attempts; retries throttling and select 5xx errors |
| `standard` | exponential backoff with random jitter plus a retry quota to prevent retry storms |
| `adaptive` | everything in `standard`, plus a client-side rate limiter that slows outgoing traffic while throttled |

## Watch out: `total_max_attempts` vs. `max_attempts`

Two similarly named settings in `Config(retries=...)` count differently:

- **`total_max_attempts`** counts *every* attempt including the initial request,
  so `1` means **zero retries**.
- **`max_attempts`** inside `Config` counts *retries after the first attempt*,
  so `1` means 2 total requests. (Confusingly, the `AWS_MAX_ATTEMPTS`
  environment variable and `~/.aws/config` use `max_attempts` to mean *total*
  attempts.)

Prefer `total_max_attempts` in Python code so the number is unambiguous.

## How this lab tests retries

For this run, the request recorder in front of the store answers roughly 25% of
your requests with a real `503 SlowDown` (including the XML error body and a
`Retry-After` header), mimicking an overloaded gateway.

## The task

The starter loads 80 records with retries disabled and drops roughly a quarter
of them. Fix the client's `Config` so `botocore` retries throttling with
backoff and all 80 records land in `records/`. Do not write your own `for` loop
around `put_object`—let the SDK's retry handler manage backoff and jitter.

### What to look for

After your run, open the request list: each `503` row should be followed a
short delay later by a retry of the same key until it succeeds with `200`.
