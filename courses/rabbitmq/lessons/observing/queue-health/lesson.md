---
title: Queues that are falling behind
summary: Find queues that hold messages but have no consumers, and meet the queue that fools that alert.
kind: query
minutes: 8
concepts: [consumer-utilisation, long-queues]
assumes: [Why queues should be short]
sources:
- "metric:rabbitmq_detailed_queue_consumers"
- "metric:rabbitmq_detailed_queue_messages_ready"
query:
  backend: victoriametrics
  language: metricsql
  range_s: 900
  examples:
  - {label: Consumers per queue, query: 'sum by (queue) (rabbitmq_detailed_queue_consumers{vhost="pipeline"})'}
  - {label: Consumer utilisation, query: 'avg by (queue) (rabbitmq_detailed_queue_consumer_utilisation{vhost="pipeline"})'}
checks:
- id: shape
  type: query
  title: Combine depth and consumers per queue
  must_include: [rabbitmq_detailed_queue_messages_ready, rabbitmq_detailed_queue_consumers, queue]
  expect:
    columns: [queue]
- id: answer
  type: query
  title: Queues in `pipeline` that had ready messages in the last 2 minutes and have no consumers
  reference: 'sum by (queue) (max_over_time(rabbitmq_detailed_queue_messages_ready{vhost="pipeline"}[2m])) > 0 unless sum by (queue) (rabbitmq_detailed_queue_consumers{vhost="pipeline"}) > 0'
  tolerance: 0.3
  hint: "Take the max over 2 minutes so a queue that was just drained still counts, then drop queues that have consumers with `unless`."
  success: "`reporting` shows up, but nothing is wrong with it: it's a batch job that drains with `basic.get` every 30 s, and polling doesn't count as a consumer. Any queue that's fed but never consumed (here maybe `orders.dead`) shows up too, and that one deserves a look."
hints:
- "`a unless b` keeps series of `a` that have no matching series in `b` (matching on the labels they share, here `queue`)."
- "Depth: `sum by (queue) (max_over_time(rabbitmq_detailed_queue_messages_ready{vhost=\"pipeline\"}[2m])) > 0`."
- "Answer: `sum by (queue) (max_over_time(rabbitmq_detailed_queue_messages_ready{vhost=\"pipeline\"}[2m])) > 0 unless sum by (queue) (rabbitmq_detailed_queue_consumers{vhost=\"pipeline\"}) > 0`"
---

One of the highest-signal alerts you can put on a RabbitMQ cluster is simple:
**messages are sitting in a queue, and nobody is consuming them.** A broken
deploy that crashed the worker fleet, an autoscaler that scaled consumers to
zero, or a consumer stuck on a startup lock all produce the exact same
signature.

Because this is a per-queue question, you read it from the `/metrics/detailed`
endpoint. Three per-queue **gauges** tell the whole story:

| Metric | What it measures | Healthy vs. unhealthy |
|---|---|---|
| `rabbitmq_detailed_queue_messages_ready` | Messages waiting in the queue for a consumer | Near `0` in steady state; rising means backlog |
| `rabbitmq_detailed_queue_consumers` | Active `basic.consume` subscriptions on the queue | `>= 1` for live queues; `0` with ready messages is suspect |
| `rabbitmq_detailed_queue_consumer_utilisation` | Fraction of time the queue could immediately push to a consumer (`0`–`1`) | Near `1.0` means consumers are ready; low + backlog means slow workers or tiny prefetch |

Notice that all three are **gauges** (point-in-time snapshots), not counters —
so you do **not** wrap them in `rate()`.

## Combining two metrics with `max_over_time` and `unless`

To find unconsumed queues that have work waiting in the `pipeline` vhost, you
need three MetricsQL building blocks:

1. **Smooth out scrape timing with `max_over_time(...[2m])`.** A queue that
   receives bursts and gets drained right before a scrape might read `0` at
   the exact instant you query it. Taking `max_over_time` over `[2m]` and
   filtering with `> 0` catches any queue that held ready messages at any
   point in the last two minutes.
2. **Align label sets with `sum by (queue)`.** Detailed metrics carry labels
   like `node`, `instance`, and `vhost` alongside `queue`. Wrapping both the
   ready-messages expression and the consumers expression in `sum by (queue)`
   collapses them to the same label set — just `{queue="..."}` — so they can
   be compared cleanly.
3. **Subtract active queues with `unless`.** In PromQL/MetricsQL, `A unless B`
   works like a set difference: it keeps every series from `A` that does
   **not** have a matching label set in `B`. Put "queues with ready messages
   `> 0`" on the left and "queues with consumers `> 0`" on the right, and only
   queues with waiting messages and zero consumers survive.

## Watch out for false positives at 3 a.m.

Before turning any query into a paging alert, run it against a healthy cluster
and see who shows up. Not every queue with `consumers == 0` is broken:

- **Polling batch jobs** that fetch messages periodically with `basic.get`
  never register a `basic.consume` subscription, so RabbitMQ always reports
  `0` consumers for them even while they are working normally.
- **Dead-letter or parking-lot queues** (like `orders.dead`) intentionally
  hold failed messages until an engineer inspects or replays them.

## Try it

Write a query listing the queues in `pipeline` that had ready messages in the
last 2 minutes and have **no** consumers. Inspect the queues it returns before
deciding which ones belong in an alert.

> [!NOTE]
> Every production alert needs a clean way to exclude known exceptions. Use a
> consistent naming convention (like `*.dead` or `batch.*`) or put polling and
> dead-letter queues in a separate vhost so your alert rule can filter them
> out with a label matcher instead of waking on-call for normal behaviour.
