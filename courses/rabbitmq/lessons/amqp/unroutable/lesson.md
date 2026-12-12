---
title: Messages that go nowhere
summary: Catch messages that match no binding instead of losing them silently.
kind: code
minutes: 8
sources:
- "metric:rabbitmq_global_messages_unroutable_dropped_total"
- "key:alternate-exchange"
concepts: [unroutable, alternate-exchange, bindings]
assumes: [Exchanges and bindings]
runtime: {timeout: 20}
checks:
- id: routed
  type: messages
  title: "`known` got the 8 orders for `eu` and `us`"
  queue: known
  count: {min: 8, max: 8}
- id: caught
  type: messages
  title: "The 4 orders for `ap` and `latam` are in `unrouted`, not lost"
  queue: unrouted
  where: {routing_key: "~^(ap|latam)$"}
  count: {min: 4, max: 4}
  hint: >-
    A message that matches no binding is dropped without an error, and with
    confirms it's even *acked*. Give `orders` an alternate exchange (a fanout
    bound to `unrouted`), or publish with `mandatory=True` and handle the
    returns by republishing them to `unrouted`.
- id: only-unrouted
  type: messages
  title: "...and `unrouted` holds nothing that had a home"
  queue: unrouted
  count: {max: 4}
  hint: An alternate exchange only receives messages the main exchange couldn't route. If `unrouted` got everything, it's bound to `orders` directly.
hints:
- "Declare a fanout exchange `orders.unrouted` and queue `unrouted`, and bind them."
- "Declare `orders` with `arguments={'alternate-exchange': 'orders.unrouted'}`."
- "In production, set the alternate exchange with a policy (`alternate-exchange` key) so you can add it to existing exchanges without redeclaring them."
---

What happens when a publisher sends a message whose routing key matches
**no binding** on the target exchange?

By default, RabbitMQ **silently drops it**. No exception, no broker log
entry—and here is the part that catches even experienced teams off guard:
**if the publisher uses confirms, RabbitMQ still sends `basic.ack`.** From
the exchange's perspective, evaluating the bindings and finding zero matches
is not an error.

This is a classic way production data disappears after a deploy changes a
routing key or removes a binding. The publishers see 100% green confirms,
and the only built-in clue is a single counter climbing:
`rabbitmq_global_messages_unroutable_dropped_total`.

### Two ways to catch unroutable messages

| Mechanism | How it works | Who finds out |
|---|---|---|
| **Alternate exchange** | The exchange forwards any message it can't route to a fallback exchange (usually a `fanout` bound to one catch-all queue). | Operators / monitoring, by alerting on that queue. |
| **`mandatory=True` flag** | On `basic_publish`, the broker returns unroutable messages back to the publisher (`basic.return`, or `UnroutableError` in Pika confirm mode). | The publisher itself, which must handle returns. |

An **alternate exchange** requires zero changes to publisher code and
protects every publisher on a shared exchange at once, making it the
standard safety net in production. Use `mandatory=True` when the publisher
itself needs to react immediately (for example, failing an HTTP request).

```text
  publisher --> [ orders (direct) ]
              |-- "eu", "us" -> [ known ]
              |
              +-- (no match) -> [ orders.unrouted (fanout) ]
                                      |
                                      v
                                [ unrouted ]
```

### Wiring an alternate exchange in Pika

Declare the fallback fanout exchange and queue first, bind them, and pass
`alternate-exchange` in the primary exchange's `arguments`:

```python
channel.exchange_declare("orders.unrouted", exchange_type="fanout", durable=True)
channel.queue_declare("unrouted", durable=True)
channel.queue_bind("unrouted", "orders.unrouted")

channel.exchange_declare(
    "orders",
    exchange_type="direct",
    durable=True,
    arguments={"alternate-exchange": "orders.unrouted"},
)
```

> [!TIP]
> In production, prefer setting `alternate-exchange` via a **RabbitMQ
> policy** rather than hardcoded declaration arguments. A policy can be
> attached to an existing exchange at any time without deleting and
> redeclaring it—and won't clash with clients declaring the exchange without
> that argument.

## Try it

The starter declares a durable direct exchange `orders` bound to queue
`known` for keys `eu` and `us`, then publishes 12 confirmed orders—8 for
`eu`/`us` and 4 for `ap`/`latam`. Run it once as-is: every publish is
confirmed, yet the 4 `ap` and `latam` orders vanish.

Give `orders` an alternate exchange (a fanout exchange bound to a durable
queue `unrouted`) so `known` keeps its 8 orders and `unrouted` catches
exclusively the 4 unroutable ones.

