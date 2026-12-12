---
title: Publish, deliver, ack and redeliver
summary: Read the broker's message flow as RED for a queueing system, and compute the redelivery ratio.
kind: query
minutes: 8
concepts: [key-metrics, broker-red-use]
assumes: [Aggregated and per-object metrics]
sources:
- "metric:rabbitmq_global_messages_redelivered_total"
- "metric:rabbitmq_global_messages_delivered_total"
query:
  backend: victoriametrics
  language: metricsql
  range_s: 900
  examples:
  - {label: The flow, query: 'sum(rate(rabbitmq_global_messages_received_total[1m])) / sum(rate(rabbitmq_global_messages_acknowledged_total[1m]))'}
  - {label: Deliveries by kind, query: 'sum(rate({__name__=~"rabbitmq_global_messages_delivered_.*_total"}[1m])) by (__name__)'}
checks:
- id: both
  type: query
  title: Divide redeliveries by deliveries, both as rates
  must_include: [redelivered, delivered, rate(]
  must_match:
  - {pattern: '/', message: "A ratio: redeliveries divided by deliveries."}
  mistakes:
  - {pattern: 'received_total', message: "Redeliveries happen on the delivery side; divide by deliveries, not publishes."}
- id: answer
  type: query
  title: The cluster's redelivery ratio over the last 5 minutes
  reference: 'sum(rate(rabbitmq_global_messages_redelivered_total[5m])) / sum(rate(rabbitmq_global_messages_delivered_total[5m]))'
  tolerance: 0.2
  expect:
    rows: {min: 1, max: 1}
  hint: "Sum each rate across nodes first, then divide: `sum(rate(a[5m])) / sum(rate(b[5m]))`."
  success: Close to zero when everything is healthy. A ratio that climbs is consumers failing and requeueing, or channels being closed under them.
hints:
- "`rabbitmq_global_messages_redelivered_total` counts deliveries flagged as redelivered."
- "Deliveries: `rabbitmq_global_messages_delivered_total`."
- "Answer: `sum(rate(rabbitmq_global_messages_redelivered_total[5m])) / sum(rate(rabbitmq_global_messages_delivered_total[5m]))`"
---

For an HTTP service, the **RED** method asks three questions: **R**ate,
**E**rrors, and **D**uration. A message broker doesn't serve synchronous
request/response cycles, so those same operational questions map onto message
flow and backlog:

| Operational question | Metric (`sum(rate(...))` for counters) | What to watch for |
|---|---|---|
| **Rate in** — how much is arriving? | `rabbitmq_global_messages_received_total` | Sudden drops (publishers down) or spikes |
| **Rate out** — how much is completing? | `..._delivered_total`, `..._acknowledged_total` | Falling behind publish rate |
| **Errors** — is anything failing? | `..._redelivered_total`, `..._unroutable_dropped_total`, `..._dead_lettered_*_total` | Sustained non-zero rates |
| **Duration / lag** — is it keeping up? | `rabbitmq_queue_messages_ready` (gauge) | Steady upward slope (backlog) |

Think of messages moving through the broker as a pipeline where every stage
has its own counter:

```text
  received ──▶ routed ──▶ delivered ──▶ acknowledged
                 │            │
                 ▼            ▼
            unroutable   redelivered (nack / channel close)
```

In healthy steady state with 1-to-1 routing, `received ≈ routed ≈ delivered ≈
acknowledged`. When two adjacent rates diverge, the gap tells you where to
look:

- **Received > routed**: messages are failing to match any binding and being
  dropped or returned. (Conversely, `routed > received` is normal when fanout
  or topic exchanges copy one publish into multiple queues.)
- **Routed > delivered**: queues are growing because consumers are too slow,
  scaled down, or disconnected.
- **Delivered > acknowledged**: consumers are taking messages off queues but
  not finishing them — either processing has slowed down, prefetch is holding
  a large batch in flight, or workers are crashing before they can ack.

## Why redeliveries are your error signal

A delivery is counted in `rabbitmq_global_messages_redelivered_total` whenever
RabbitMQ hands out a message that was already delivered before. That happens
for three main reasons: a consumer sent `basic.nack` or `basic.reject` with
`requeue=true`, a consumer's channel or TCP connection closed while messages
were still unacknowledged, or a consumer exceeded the acknowledgement timeout.

A tiny burst of redeliveries during a rolling deploy is completely normal:
dying pods drop their in-flight messages and surviving pods pick them up. A
**sustained** redelivery rate, however, means something is actively broken —
a poison message crashing every worker that touches it, a downstream database
outage triggering requeues, or a consumer loop stuck in failure.

## Building a ratio in MetricsQL

Raw redelivery counts are hard to interpret across different traffic levels:
50 redeliveries per second is a five-alarm fire at 100 deliveries/s (50%
failing), yet barely background noise at 50,000 deliveries/s (0.1%). Dividing
redeliveries by total deliveries gives a scale-independent **redelivery
ratio** between `0` and `1`.

Two PromQL details matter when writing that ratio:

1. **Aggregate before dividing.** Sum each node's `rate()` across the cluster
   first, then divide the two cluster totals. If you divided node-by-node and
   summed the results, you would add three separate fractions together instead
   of computing a cluster ratio.
2. **Use a wider window (`[5m]`).** A 5-minute rate window smooths out brief
   deploy blips while still catching any real retry storm quickly. And divide
   by `delivered_total`, not `received_total` — redeliveries happen on the
   delivery side.

## Try it

Write a query for the cluster's **redelivery ratio**: redeliveries divided by
deliveries across the whole cluster over the last 5 minutes.

> [!TIP]
> Ratios beat raw rates for paging alerts. Alerting on a redelivery ratio
> above `0.05` or `0.10` for 5 minutes stays meaningful whether your cluster
> handles 50 messages/s overnight or 50,000 messages/s at peak.
