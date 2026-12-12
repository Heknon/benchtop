---
title: Dead-letter exchanges
summary: Send rejected messages to a dead-letter queue instead of dropping them.
kind: code
minutes: 7
sources:
- "metric:rabbitmq_global_messages_dead_lettered_rejected_total"
- "key:x-dead-letter-exchange"
concepts: [dead-lettering]
assumes: [Nack, reject and requeue]
runtime: {timeout: 30}
broker:
  during:
  - at_s: 3
    action: publish
    routing_key: orders
    count: 16
    json: {id: "ord-{n}", qty: 2}
    properties: {content_type: application/json}
    say: published 16 valid orders to `orders`
  - at_s: 3
    action: publish
    routing_key: orders
    count: 4
    json: {id: "bad-{n}", qty: -1}
    properties: {content_type: application/json}
    say: published 4 orders with a negative quantity
checks:
- id: dlx-arg
  type: queue
  title: "`orders` names a dead-letter exchange"
  where: {name: orders, durable: true, arguments: {x-dead-letter-exchange: orders.dlx}}
  hint: 'Declare `orders` with `arguments={"x-dead-letter-exchange": "orders.dlx"}`.'
- id: dlx
  type: exchange
  title: The dead-letter exchange `orders.dlx` exists
  where: {name: orders.dlx}
- id: bound
  type: binding
  title: "`orders.dead` is bound to `orders.dlx`"
  where: {source: orders.dlx, destination: orders.dead}
  hint: Declare `orders.dead` and bind it to `orders.dlx` (a fanout exchange needs no routing key).
- id: dead
  type: messages
  title: The four invalid orders are in `orders.dead`, dead-lettered as `rejected`
  queue: orders.dead
  where: {death_reason: rejected, json: {qty: -1}}
  count: {min: 4, max: 4}
  hint: Reject invalid orders with `basic_reject(delivery_tag, requeue=False)` (or `basic_nack(..., requeue=False)`); the broker then republishes them to the queue's dead-letter exchange.
- id: no-valid-dead
  type: messages
  title: No valid order was dead-lettered
  queue: orders.dead
  where: {json: {qty: 2}}
  count: {max: 0}
  hint: Ack valid orders; reject only the ones with `qty` below 1.
- id: drained
  type: queue
  title: "`orders` is empty at the end"
  where: {name: orders, messages: 0}
  hint: Consume until the queue has been idle for a few seconds, and ack or reject every message.
hints:
- "Declare the exchange and the dead-letter queue first: `exchange_declare('orders.dlx', 'fanout', durable=True)`, then `queue_declare('orders.dead', durable=True)` and `queue_bind('orders.dead', 'orders.dlx')`."
- "`queue_declare('orders', durable=True, arguments={'x-dead-letter-exchange': 'orders.dlx'})`."
- "In the handler: `if order['qty'] < 1: ch.basic_reject(method.delivery_tag, requeue=False)`."
---

When a consumer encounters a message it cannot process—malformed JSON, a
deleted user ID, or an order with a negative quantity—it faces an ugly choice.
Nacking with `requeue=True` puts the message right back at the head of the
queue, where it will be delivered and fail again in an endless loop. Rejecting
with `requeue=False` breaks the loop, but silently destroys the message
forever, erasing both the data and any evidence of what went wrong.

A **dead-letter exchange** (DLX) gives you a third option. When a queue is
configured with `x-dead-letter-exchange`, RabbitMQ does not throw rejected
messages away. Instead, it republishes them to that exchange, where you can
route them into a **dead-letter queue** (DLQ) for inspection, alerting, or
later replay.

```text
orders ──reject(requeue=False)──▶ orders.dlx (fanout)
                                         │
                                         ▼
                                    orders.dead
```

## What triggers dead-lettering?

Rejection is only one of four events that send a message to a queue's DLX. In
each case, RabbitMQ records the reason on the message:

| Reason in `x-death` | Why it happened |
|---|---|
| `rejected` | A consumer called `basic_reject` or `basic_nack` with `requeue=False` |
| `expired` | The message's TTL elapsed before a consumer took it |
| `maxlen` | The queue hit its length limit and evicted the message |
| `delivery_limit` | A quorum queue exceeded its redelivery cap |

When RabbitMQ dead-letters a message, it attaches an **`x-death`** header—a
list of records showing which queue the message came from, the `reason`, when
it died, its original exchange and routing keys, and a `count` of how many
times it has been dead-lettered from that queue. That header is how operators
diagnose failures in a DLQ and how retry topologies count attempts.

## Wiring up a DLX

A dead-letter exchange is just an ordinary exchange that you declare yourself.
Using a `fanout` exchange is common when every dead letter from a queue should
land in a single DLQ regardless of its original routing key. (If you use a
`direct` or `topic` exchange, the broker reuses the message's original routing
key unless you also set `x-dead-letter-routing-key`.)

> [!WARNING]
> RabbitMQ does not validate that a queue's `x-dead-letter-exchange` exists
> when you declare the queue. If the exchange is missing—or has no queue bound
> to it—dead-lettered messages are **silently dropped**. Always declare the
> DLX, the DLQ, and their binding before messages start flowing.

## Try it

Update the starter to wire up dead-lettering and consume from `orders`:

1. Declare a durable `fanout` exchange named `orders.dlx`, a durable queue
   named `orders.dead`, and bind `orders.dead` to `orders.dlx`.
2. Declare `orders` as a durable queue with
   `arguments={"x-dead-letter-exchange": "orders.dlx"}`.
3. Three seconds after your script starts, the lab publishes 20 orders: 16
   valid (`qty: 2`) and 4 invalid (`qty: -1`). Ack the valid orders and reject
   the invalid ones with `requeue=False` so they route to `orders.dead`.
4. Let the consumer exit cleanly once the queue is quiet.

**Run** inspects `orders.dead` afterwards and verifies each message's
`x-death` header.

> [!NOTE]
> In production, prefer setting the DLX via a **policy** rather than a queue
> argument so you can change or add it later without deleting the queue. You
> will practice that in *Policies instead of arguments*.
