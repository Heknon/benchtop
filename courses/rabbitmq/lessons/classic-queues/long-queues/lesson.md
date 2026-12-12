---
title: Why queues should be short
summary: Find the deepest queue in the pipeline with one MetricsQL query, and learn why depth is a risk.
kind: query
minutes: 8
concepts: [long-queues, lazy-queues]
assumes: [A queue lives on one node]
query:
  backend: victoriametrics
  language: metricsql
  range_s: 900
  examples:
  - {label: Messages per queue right now, query: 'sum by (queue) (rabbitmq_detailed_queue_messages{vhost="pipeline"})'}
  - {label: Ready vs unacked for one queue, query: 'sum by (queue) (rabbitmq_detailed_queue_messages_ready{queue="reporting"})'}
checks:
- id: per-queue
  type: query
  title: One row per queue, from the per-queue metrics
  must_include: [queue, rabbitmq_detailed_queue_messages]
  expect:
    columns: [queue]
  mistakes:
  - {pattern: 'rabbitmq_queue_messages\b', message: "`rabbitmq_queue_messages` (no `detailed`) is aggregated per node: it has no `queue` label. The per-queue series come from the `/metrics/detailed` endpoint."}
- id: answer
  type: query
  title: The single deepest queue in the `pipeline` vhost, right now
  reference: 'topk(1, sum by (queue) (rabbitmq_detailed_queue_messages{vhost="pipeline"}))'
  expect:
    rows: {min: 1, max: 1}
  tolerance: 0.25
  hint: "Sum by `queue` (each queue is reported by its node), then keep the top one with `topk(1, ...)`."
  success: "That's `reporting`: a batch job that drains every 30 s, so its depth is a sawtooth. Short and bounded is fine; growing without bound is not."
hints:
- "`rabbitmq_detailed_queue_messages` has one series per queue, labelled `vhost` and `queue`."
- "`topk(1, expr)` keeps the series with the highest value."
- "Answer: `topk(1, sum by (queue) (rabbitmq_detailed_queue_messages{vhost=\"pipeline\"}))`"
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_classic_queue_store_v2.beam"
- "metric:rabbitmq_queue_messages_bytes"
- "metric:rabbitmq_queue_messages_paged_out"
---

RabbitMQ is built to move messages quickly from publishers to consumers—it is
a **buffer**, not a database. When queues stay short (messages arrive and are
consumed within seconds), RabbitMQ runs fast, uses little memory, and recovers
in seconds. When a queue grows deep, four operational costs compound on its
home node:

- **Memory and disk I/O.** Even with CQv2 and early paging, every queued
  message still occupies index entries and disk space. Deep backlogs force
  heavy disk writes on enqueue and heavy disk reads later when consumers catch
  up—driving up I/O latency for every other queue on that node.
- **Slow restarts.** When a node starts, it must recover and rebuild queue
  indices from disk. Millions of queued messages can stretch a routine 10 s
  restart into several minutes of downtime.
- **Painful mirror synchronisation.** For classic mirrored queues (covered in
  the next module), a restarted or newly added mirror must copy the entire
  backlog while **blocking the queue**. A 1,000-message sync is invisible; a
  10-million-message sync stalls production.
- **End-to-end latency.** Classic queues are FIFO: a fresh message entering a
  queue with 500,000 messages ahead of it waits for all 500,000 to drain first.

### Reading per-queue depth in Prometheus / MetricsQL

When you are on call, the first question is: *"Which queue is deep, and is it
draining or growing?"*

RabbitMQ's Prometheus plugin exposes two levels of queue metrics:

- `/metrics` (aggregated): metrics like `rabbitmq_queue_messages` sum across an
  entire node and have **no `queue` label**, avoiding cardinality explosions on
  clusters with thousands of queues.
- `/metrics/detailed` (per-queue): metrics prefixed with `rabbitmq_detailed_`
  include `vhost` and `queue` labels. This lab scrapes them for the `pipeline`
  vhost.

To see every queue's current depth (collapsing any per-node scrape labels into
one row per queue):

```promql
sum by (queue) (rabbitmq_detailed_queue_messages{vhost="pipeline"})
```

When reading depth over time, distinguish two patterns:

```text
  Healthy batch (bounded)        Stuck consumer (unbounded)
     /\    /\    /\                          /
    /  \  /  \  /  \                        /
  _/    \/    \/    \__          __________/
```

A periodic **sawtooth** that drains back to zero is normal for a scheduled
batch job; a queue that climbs steadily without draining signals a dead or
under-provisioned consumer.

## Try it

Write a MetricsQL query that returns **only the single deepest queue** in the
`pipeline` vhost right now, along with its message count. Run it a few times
over a minute to see how its depth behaves.

> [!TIP]
> Alerting on raw queue depth alone pages you for every healthy batch job.
> Combining a threshold with a positive growth rate—such as depth above `N`
> **and** `deriv(...[10m]) > 0`—catches genuinely stuck consumers without
> false alarms.

