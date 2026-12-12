---
title: Delayed retries
summary: Retry transient failures after a delay with a TTL queue, and park what keeps failing.
kind: code
minutes: 10
sources:
- "key:x-dead-letter-routing-key"
- "metric:rabbitmq_global_messages_dead_lettered_expired_total"
concepts: [retry-patterns, ttl-expiry]
assumes: [Dead-letter exchanges]
runtime: {timeout: 30}
ledger: {fail_first: 2, poison_ids: [job-4]}
broker:
  setup:
    queues:
    - {name: work}
    - {name: work.parked}
  during:
  - at_s: 2
    action: publish
    routing_key: work
    count: 10
    json: {id: "job-{n}"}
    properties: {content_type: application/json, message_id: "job-{n}"}
    say: published 10 jobs to `work`
checks:
- id: retry-queue
  type: queue
  title: "`work.retry` holds messages for 1 s, then dead-letters them back to `work`"
  where:
    name: work.retry
    arguments: {x-message-ttl: {gte: 1000}, x-dead-letter-exchange: "", x-dead-letter-routing-key: work}
  hint: "Declare `work.retry` with `x-message-ttl` 1000, `x-dead-letter-exchange` `\"\"` (the default exchange) and `x-dead-letter-routing-key` `work`."
- id: applied
  type: ledger
  title: Every job except the poison one was applied exactly once, after at most 3 attempts
  applied: {count: 9, each_once: true, not_ids: [job-4]}
  attempts: {max: 3}
  hint: The downstream fails each job's first two attempts with HTTP 503 and succeeds on the third.
- id: delay
  type: ledger
  title: Retries waited at least a second
  attempts: {min_gap_ms: 900}
  hint: Don't requeue a failed job; publish it to `work.retry` and ack the original. The TTL is the delay.
- id: parked
  type: messages
  title: "The permanent failure `job-4` is parked in `work.parked`"
  queue: work.parked
  where: {json: {id: job-4}}
  count: {min: 1, max: 1}
  hint: HTTP 422 means the downstream will never accept it. Park it (at once, or after the third attempt).
- id: drained
  type: queue
  title: "`work` and `work.retry` are empty at the end"
  where: {name: "~^work(\\.retry)?$", messages: 0}
  count: {min: 2, max: 2}
hints:
- "The retry loop: `work` → (fail) → publish to `work.retry` → TTL expires → dead-lettered to the default exchange with routing key `work` → back in `work`."
- "Each pass through `work.retry` adds to the `x-death` header: find the entry with `queue == 'work.retry'` and read its `count`. Attempts = count + 1."
- "`except HTTPError as e: if e.code == 422 or attempts >= 3: park else: retry`."
---

In the previous lesson, failed messages were republished straight back to the
main queue and retried milliseconds later. That fails badly against transient
outages: if a downstream API returns HTTP 503 because it is restarting or
overloaded, immediate retries hammer it harder and burn through all your
attempts before it has a chance to recover. Calling `time.sleep()` inside the
consumer is just as bad—it blocks the worker from processing healthy jobs,
holds its prefetch buffer hostage, and risks tripping the consumer timeout.

RabbitMQ has no built-in "deliver this message in 1 second" feature (outside
the delayed-message plugin), so you compose one from two primitives you
already know: a **TTL queue with no consumers** and a **dead-letter exchange**.

```text
work ──▶ Consumer ──503 & attempts < 3──▶ work.retry
 ▲          │                              (TTL 1 s,
 │     422 or max                         no consumers)
 │          ▼                                  │
 │     work.parked                          expires
 │                                             │
 └── DLX "" + routing_key "work" ◀─────────────┘
```

Here is how the loop works:

1. Declare a queue `work.retry` with `x-message-ttl: 1000`,
   `x-dead-letter-exchange: ""` (the default exchange), and
   `x-dead-letter-routing-key: "work"`. Never attach a consumer to it.
2. When a transient failure occurs, publish the message to `work.retry` and
   ack the original delivery from `work`.
3. The message sits untouched in `work.retry` for 1 second, expires, and is
   dead-lettered back onto `work` via the default exchange.

## Counting attempts with `x-death`

Every time a message expires from `work.retry`, RabbitMQ records the trip in
the message's `x-death` header—a list of dictionaries inside `props.headers`.
Each entry looks roughly like:

```python
{"queue": "work.retry", "reason": "expired", "count": 2, ...}
```

To find the current attempt number, scan `(props.headers or {}).get("x-death", [])`
for the entry where `entry.get("queue") == "work.retry"` and add 1 to its
`count` (if no entry exists yet, this is attempt 1). Be sure to pass the
incoming `props` to `basic_publish` when sending to `work.retry` so the
existing `x-death` header is preserved across trips.

## Two rules that keep delayed retries safe

- **Classify errors and cap attempts.** Permanent failures (like HTTP 422)
  will never succeed—park them right away or after the cap, otherwise they
  circulate forever.
- **Use one fixed TTL per retry queue.** Because classic queues only check
  expiry at the head of the queue, mixing different per-message `expiration`
  values in a single retry queue causes short delays to get stuck behind long
  ones. For exponential backoff in production, declare separate queues per
  tier (`work.retry.1s`, `work.retry.10s`, `work.retry.60s`).

## Try it

The lab publishes 10 jobs to `work`. The downstream ledger fails each job's
first two attempts with **HTTP 503** (transient) and succeeds on the third—
except `job-4`, which always fails with **HTTP 422** (permanent). The starter
currently nacks every failure with `requeue=True`.

1. Declare `work.retry` with a 1-second TTL dead-lettering back to `work`
   through the default exchange (`""`).
2. Update the consumer to retry 503s via `work.retry` up to **3 attempts**
   total, park 422s and exhausted jobs in `work.parked`, and ack every
   original delivery.
3. **Run** verifies that all 9 healthy jobs were applied once with at least a
   ~1 s gap between attempts, `job-4` is parked in `work.parked`, and both
   `work` and `work.retry` are drained.
