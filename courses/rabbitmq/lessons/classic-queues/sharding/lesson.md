---
title: Spreading load with a consistent hash exchange
summary: Split one hot stream over four queues so that each key always lands in the same queue.
kind: code
minutes: 10
concepts: [sharding, exchange-types]
assumes: [One queue, one core, Exchanges and bindings]
runtime: {timeout: 30}
checks:
- id: exchange
  type: exchange
  title: An `x-consistent-hash` exchange named `orders` exists
  where: {name: orders, type: x-consistent-hash}
  hint: "Declare it with `exchange_type='x-consistent-hash'`; the plugin is enabled on this cluster."
- id: bindings
  type: binding
  title: Four queues are bound to it, each with a weight
  where: {source: orders, routing_key: "~^[0-9]+$"}
  count: {min: 4, max: 4}
  hint: "With a consistent hash exchange the binding key is the queue's weight, a number as a string such as `\"1\"`."
- id: published
  type: stats
  title: 4000 orders were published
  published: {min: 4000, max: 4000}
- id: affinity
  type: disjoint
  title: Every customer's orders landed in exactly one queue
  queues: [orders.1, orders.2, orders.3, orders.4]
  hint: Publish with the customer id as the routing key; the exchange hashes the key, so one key always picks the same queue.
- id: q1
  type: messages
  title: "`orders.1` got a fair share (700 to 1300)"
  queue: orders.1
  count: {min: 700, max: 1300}
  hint: Give the four bindings equal weights and use many different routing keys.
- id: q2
  type: messages
  title: "`orders.2` got a fair share (700 to 1300)"
  queue: orders.2
  count: {min: 700, max: 1300}
- id: q3
  type: messages
  title: "`orders.3` got a fair share (700 to 1300)"
  queue: orders.3
  count: {min: 700, max: 1300}
- id: q4
  type: messages
  title: "`orders.4` got a fair share (700 to 1300)"
  queue: orders.4
  count: {min: 700, max: 1300}
hints:
- "`channel.exchange_declare('orders', exchange_type='x-consistent-hash', durable=True)`"
- "`channel.queue_bind(f'orders.{n}', 'orders', routing_key='1')` for n in 1..4: equal weights."
- "Publish with `routing_key=f'customer-{c}'`. A routing key that's the same for every message sends everything to one queue."
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_amqqueue_process.beam"
- "course/evidence/spike2.py"
---

When a single classic queue hits its one-core ceiling, the standard fix is
**sharding**: splitting one logical stream across several queues so BEAM can
schedule them across multiple cores (and, with different home nodes, across
multiple nodes).

The catch is **ordering**. If you scatter messages round-robin across four
queues, two events for the same customer—say `order.created` followed by
`order.cancelled`—can land in different queues and be processed out of order by
concurrent consumers. You want messages with the **same key** (customer,
account, or order ID) to always land in the **same queue**, while spreading
different keys evenly across all shards.

### How `x-consistent-hash` works

RabbitMQ ships with the **consistent hash exchange** plugin
(`x-consistent-hash`, already enabled on this cluster). Instead of matching a
routing key against a pattern, it hashes each message's routing key onto a
hash ring and routes the message to one bound queue:

```text
  Publish (routing_key = "customer-42")
                  |
                  v
    [ orders (x-consistent-hash) ]
       |        |        |        |
    w="1"    w="1"    w="1"    w="1"
       v        v        v        v
   orders.1 orders.2 orders.3 orders.4
              ^
              +-- customer-42 ALWAYS lands here
```

- **Binding keys are weights.** When binding a queue to an `x-consistent-hash`
  exchange, the binding key must be a positive integer string (such as `"1"` or
  `"10"`). Each queue owns a share of the ring proportional to its weight—equal
  weights produce an even split.
- **Deterministic affinity.** The same routing key hashes to the same point on
  the ring every time, so all orders for `customer-42` go to the same shard.
- **Minimal reshuffling.** If you later add a fifth queue, only about 1/5 of
  keys move to it instead of reshuffling every key.

```python
channel.exchange_declare("orders", exchange_type="x-consistent-hash", durable=True)
channel.queue_bind("orders.1", "orders", routing_key="1")  # weight = 1
```

Two practical rules make sharding work in production:

1. **Use high-cardinality routing keys.** If every message uses the same
   routing key (like `"orders"`), every message hashes to the same shard.
2. **Mind consumer concurrency.** Hashing guarantees per-key order *inside the
   queue*, not across parallel consumers on the same shard.

## Try it

The starter script publishes 4,000 orders across 400 customers into a `direct`
exchange and a single queue. Update it so that:

- `orders` is declared as an `x-consistent-hash` exchange;
- queues `orders.1` through `orders.4` are declared and bound to `orders` with
  equal weights (`"1"`);
- each message is published with its **customer ID** (for example,
  `f"customer-{customer}"`) as the routing key.

Leave the messages in the queues: the grader inspects all four queues to verify
that every customer's orders landed in exactly one queue and that each shard
received a roughly even share.

> [!TIP]
> To preserve strict per-key ordering end to end, run **one consumer per
> shard** (or enable Single Active Consumer on each shard). Four shards with
> one consumer each gives you 4x parallelism with per-customer ordering.

