---
title: Prefetch and acks for throughput
summary: Tune a consumer so the broker never waits for it, without hoarding the queue.
kind: code
minutes: 10
sources:
- "metric:rabbitmq_channel_messages_acked_total"
- "metric:rabbitmq_queue_consumer_capacity"
concepts: [throughput-tuning, prefetch]
assumes: [Prefetch and fair dispatch]
runtime: {timeout: 3}
broker:
  drain: [work]
  setup:
    queues:
    - {name: work, durable: true}
    publish:
    - {routing_key: work, count: 9000, body: "job {n}"}
checks:
- id: finished
  type: exit
  title: The consumer works through all 9,000 jobs within 3 seconds
  hint: With prefetch 1 the broker sends one message and waits for its ack. That round trip, 9,000 times, is the bottleneck.
- id: delivered
  type: stats
  title: Each of the 9,000 jobs was delivered once
  delivered: {min: 9000, max: 9000}
  redelivered: {max: 0}
  hint: A redelivery means a message went back to the queue unacked. Ack everything before closing the channel.
- id: drained
  type: messages
  title: Every job was acknowledged, so nothing is left in `work`
  queue: work
  count: {max: 0}
  hint: After the last message, ack whatever the last batch didn't cover (`multiple=True` on the last delivery tag).
- id: manual-acks
  type: events
  title: The consumer uses manual acks
  event: consumer.created
  where: {queue: work, ack_required: true}
  hint: "`auto_ack=True` is fast because it gives up the guarantee: a crash loses every message in flight. Keep manual acks."
- id: bounded
  type: events
  title: Its prefetch is bounded (between 50 and 1,000)
  event: consumer.created
  where: {queue: work, prefetch_count: {gte: 50, lte: 1000}}
  hint: "Prefetch 0 means unlimited: the consumer would take the whole backlog and starve every other consumer. Pick a number."
hints:
- "Raise `basic_qos(prefetch_count=...)` to a few hundred."
- "Ack every 100th message with `channel.basic_ack(method.delivery_tag, multiple=True)`."
- Remember the final partial batch before you close the channel.
---

Even when a consumer's own processing takes zero time, two AMQP protocol
settings decide how fast it can drain a queue: **prefetch** and **how
often it acknowledges**.

## Two levers: prefetch and batched acks

**Prefetch** (`basic.qos prefetch_count`) is the consumer's receive
window—the maximum number of delivered, unacknowledged messages the broker
will keep in flight on that channel. With `prefetch_count=1`, the broker
sends one message and stops until the ack travels all the way back. The
consumer and the broker take turns sitting idle for every single message.

**Acknowledgements** are AMQP frames too. Sending one `basic.ack` per
message doubles the frame count on the wire and forces the broker's
channel and queue processes to handle an ack for every delivery. Setting
`multiple=True` lets a single `basic.ack(delivery_tag, multiple=True)`
acknowledge every unacked message up to that tag in one frame.

```text
prefetch=1, ack each:
  [broker] ─msg 1─▶ [consumer] ─ack 1─▶ [broker] (idle)

prefetch=250, batch ack (multiple=True):
  [broker] ─msg 1..250─▶ [consumer]
                         [consumer] ─ack 100 (multi)─▶
```

## Choosing a prefetch value

By the same pipeline math as publisher confirms, your prefetch should
cover `consumer rate × RTT` with headroom to spare. A consumer processing
2,000 msg/s over a 2 ms network needs at least 4 messages in flight just
to hide the wire; **100 to 300** is a common production sweet spot.

Both extremes hurt:

- **Too low** starves the consumer while it waits for the next delivery.
- **Too high** (or `prefetch_count=0`, which means *unlimited*) lets one
  fast consumer hoard thousands of messages in RAM, starving peer
  consumers and triggering a massive redelivery storm if it crashes.

> [!WARNING]
> Batching acks with `multiple=True` requires flushing the **final partial
> batch** when you stop consuming. If you ack every 100th message and
> close the channel at message 9,050 without acking the last 50, the
> broker immediately requeues them as redeliveries.

## What to watch on the broker

- `rabbitmq_queue_consumer_capacity` (*Consumer utilisation* in the
  management UI): the fraction of time the queue could push to a consumer
  immediately. Well below `1.0` while a backlog exists means consumers'
  prefetch windows are full—consumers, not the broker, are the bottleneck.
- `rabbitmq_channel_messages_acked_total` vs delivered: acks lagging
  deliveries signals slow processing or an oversized prefetch.
- `messages_unacknowledged` per queue: should stay near `prefetch ×
  consumers`; far higher means a consumer forgot to set prefetch (`0`).

## Try it

Before your code runs, the lab loads 9,000 jobs into the durable `work`
queue. The starter consumes them with `prefetch_count=1` and one ack per
message. The jobs themselves do no work, so protocol round trips alone
cause the script to hit the 3-second timeout.

Update the consumer to finish all 9,000 jobs within 3 seconds while
keeping **manual acks** (do not switch to `auto_ack=True`, which drops
at-least-once guarantees):

1. Set a bounded `prefetch_count` (between 50 and 1,000—e.g. 250).
2. Acknowledge in batches using `multiple=True` (e.g. every 100 messages).
3. Flush any remaining unacked messages before cancelling and closing.

> [!NOTE]
> When each job does real I/O (a database write or HTTP call), prefetch
> alone stops helping once the worker is busy. Scale throughput by adding
> more consumers or processing messages concurrently and acking each as it
> completes.
