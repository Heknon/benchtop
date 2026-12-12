---
title: Length limits and overflow
summary: Bound a queue's length, and make the publisher slow down instead of losing orders.
kind: code
minutes: 8
sources:
- "metric:rabbitmq_global_messages_dead_lettered_maxlen_total"
- "course/evidence/amqp_basics.py"
concepts: [max-length]
assumes: [Publisher confirms]
runtime: {timeout: 45}
ledger: {latency_ms: 20}
broker:
  setup:
    queues:
    - {name: orders, arguments: {x-max-length: 10, x-overflow: reject-publish}}
checks:
- id: bounded
  type: peak
  title: "`orders` never held more than 10 ready messages"
  queue: orders
  ready: {max: 10}
- id: none-lost
  type: sequence
  title: Every one of the 200 orders reached the ledger
  source: ledger
  field: seq
  expect: {from: 0, to: 199}
  lost: 0
  duplicates: 0
  hint: >-
    A nack from a `reject-publish` queue means "not taken, try again later".
    Catch `pika.exceptions.NackError`, wait a little, and publish the same
    order again.
- id: exit
  type: exit
  title: The program finished cleanly
hints:
- With `channel.confirm_delivery()`, `basic_publish` raises `pika.exceptions.NackError` when the broker refuses the message.
- "Wrap each publish in a loop: `while True: try: publish; break; except NackError: time.sleep(0.05)`."
- Don't skip to the next order on a nack. That's exactly how the starter loses data.
---

An unbounded queue is a ticking time bomb. If a downstream database stalls or
consumers stop keeping up, messages pile up until the RabbitMQ node trips its
memory or disk alarm. At that point, the broker blocks *every* publisher on
the node—turning one slow service into a cluster-wide outage.

**Length limits** protect the broker by capping how much a single queue can
hold: `x-max-length` caps the message count, and `x-max-length-bytes` caps
total payload bytes (the policy equivalents are `max-length` and
`max-length-bytes`). Once a queue reaches its limit, the **`x-overflow`**
setting decides what happens to incoming traffic:

| `x-overflow` | When the queue is full | What the publisher sees |
|---|---|---|
| `drop-head` (default) | The **oldest** message is evicted (or dead-lettered with reason `maxlen`) | Nothing—publish succeeds |
| `reject-publish` | The **newest** message is refused | `basic.nack` (if confirms are on) |
| `reject-publish-dlx` | The newest message is refused *and* dead-lettered | `basic.nack` (if confirms are on) |

## Choosing an overflow mode

`drop-head` makes sense for "latest state wins" streams like sensor readings
or live dashboards, where old values are stale anyway. For business events like
orders, it is dangerous: it silently discards the oldest unprocessed work. On
this cluster, sending messages `0` through `4` into a queue capped at 3 with
`drop-head` silently drops `0` and `1` and keeps only `2`, `3`, and `4`.

`reject-publish` flips the behavior into **backpressure**: the queue protects
its existing messages and tells the publisher to slow down.

```text
Publisher ──publish──▶ orders (max 10, reject-publish)
   ▲                         │
   └── basic.nack (full) ────┘ ──▶ Consumer (20 ms/order)
```

> [!IMPORTANT]
> `reject-publish` only prevents data loss if the publisher enables **publisher
> confirms** (`channel.confirm_delivery()`) and retries on a nack. Without
> confirms, RabbitMQ still refuses the message when the queue is full, and the
> publisher never finds out it was dropped.

## What the limit actually counts

Length limits count **ready** messages only—messages waiting in the queue to
be delivered. Messages already delivered to a consumer and waiting for an ack
(`unacked`) are not counted. That means a queue with `x-max-length: 10` and a
consumer with `prefetch_count=5` can hold up to 10 ready plus 5 unacked
messages in flight at once.

## Try it

The lab pre-declares `orders` with `x-max-length: 10` and
`x-overflow: reject-publish`. The starter runs a consumer that writes each
order to the ledger (20 ms latency) alongside a publisher that fires 200
orders as fast as it can with confirms enabled. Whenever the queue fills up,
Pika raises `pika.exceptions.NackError`—and the starter currently increments a
counter and moves on, losing the order.

Fix the publisher so that every order gets through: when `basic_publish` raises
`pika.exceptions.NackError`, pause briefly (e.g. `time.sleep(0.05)`) and retry
the **same** order until the broker confirms it. **Run** verifies that `orders`
never exceeded 10 ready messages and that all 200 sequence numbers reached the
ledger with zero losses or duplicates.

> [!NOTE]
> A short fixed sleep works here because the consumer drains steadily. In
> production, use exponential backoff with jitter and alert when nacks persist:
> a queue that stays full means your consumers cannot keep up with demand.
