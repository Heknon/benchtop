---
title: Finding messages that vanish
summary: Orders are being published and confirmed, yet some never reach any queue. Find where they disappear.
kind: query
minutes: 8
concepts: [unroutable, key-metrics]
assumes: [Publish, deliver, ack and redeliver]
sources:
- "metric:rabbitmq_global_messages_unroutable_dropped_total"
- "metric:rabbitmq_channel_messages_unroutable_dropped_total"
scenario:
  note: This lesson changed the order publisher.
  chaos:
    orders: {mandatory: false, routing_key: "order.cancelled.{region}"}
query:
  backend: victoriametrics
  language: metricsql
  range_s: 900
  examples:
  - {label: Routed vs received, query: 'sum(rate(rabbitmq_global_messages_routed_total[1m])) / sum(rate(rabbitmq_global_messages_received_total[1m]))'}
  - {label: Returned to publishers, query: 'sum(rate(rabbitmq_global_messages_unroutable_returned_total[1m]))'}
checks:
- id: metric
  type: query
  title: Use the unroutable-dropped counter
  must_include: [unroutable_dropped, rate(]
  mistakes:
  - {pattern: 'unroutable_returned', message: "Returned messages went back to a publisher that set `mandatory`. These ones were never returned to anyone."}
- id: answer
  type: query
  title: Messages dropped as unroutable per second, on each node
  reference: 'sum by (node) (rate(rabbitmq_global_messages_unroutable_dropped_total[2m]))'
  tolerance: 0.25
  expect:
    top: {node: rmq1}
    value: {gt: 5}
  hint: "Group by `node`: the drop is counted on the node the publisher is connected to."
  success: "rmq1 drops tens of orders a second. The publisher sends `order.cancelled.<region>`, which no binding matches, without `mandatory`, so the broker confirms and discards them. A publisher with confirms is not protected from this."
hints:
- "A message that matches no binding is *unroutable*. With `mandatory=false` it's dropped and counted."
- "`rabbitmq_global_messages_unroutable_dropped_total` has a `node` label."
- "Answer: `sum by (node) (rate(rabbitmq_global_messages_unroutable_dropped_total[2m]))`"
---

The hardest message-loss bugs to catch are the ones that raise **no errors
anywhere**. The publisher has publisher confirms enabled, receives a clean
`basic.ack` for every message, and logs zero exceptions — yet consumers never
see the messages and every queue stays empty.

The usual culprit is **unroutable messages**: a publish arrived at an
exchange whose bindings didn't match its routing key. Many engineers assume
publisher confirms protect against this, but a confirm only means the broker
*accepted responsibility* for the message. If `mandatory=false` (the AMQP
default) and no binding matches, RabbitMQ's contract is to discard the
message and still confirm it.

```text
  publish ─▶ exchange ─▶ binding match?
               ├─ yes ─▶ queue (routed)
               └─ no  ─▶ alternate exchange?
                           ├─ yes ─▶ AE (routed)
                           └─ no  ─▶ mandatory?
                               ├─ true  ─▶ basic.return
                               └─ false ─▶ dropped + ack!
```

What happens to an unroutable message — and which counter records it —
depends on how the publisher and exchange are configured:

| Configuration | Broker behaviour | Global counter incremented |
|---|---|---|
| `mandatory=true` | Returns the message (`basic.return`) to the publisher before confirming | `rabbitmq_global_messages_unroutable_returned_total` |
| `mandatory=false` *(default)* | Silently discards the message and still sends a publisher confirm | `rabbitmq_global_messages_unroutable_dropped_total` |
| Alternate exchange (`alternate-exchange`) | Routes the message to the fallback exchange instead | `rabbitmq_global_messages_routed_total` |

## Locating the drops in MetricsQL

Because `rabbitmq_global_messages_unroutable_dropped_total` is a cumulative
counter, wrap it in `rate(...[2m])` to measure drops per second over the last
two minutes.

Instead of collapsing the whole cluster with `sum(...)`, group the result
with `sum by (node)`. Exchange routing happens inside the **channel process**
on the specific node the publisher is connected to, so the drop is recorded
only on that node. Seeing which node has non-zero drops immediately narrows
down which node's connections and channels to inspect next.

**This lesson has changed the order publisher**: it now publishes a stream of
messages with routing keys that match no binding, using `mandatory=false`.
Everything in the pipeline reports green.

## Try it

Write a query showing, **per node**, how many messages per second are being
dropped as unroutable. Look at which node lights up — and think about why
only that node sees the drops.

> [!TIP]
> `rabbitmq_global_messages_unroutable_dropped_total` belongs in every
> production alert suite. On a healthy cluster its rate should be zero; the
> moment it rises above zero, a misconfigured routing key or missing binding
> is silently eating data.
