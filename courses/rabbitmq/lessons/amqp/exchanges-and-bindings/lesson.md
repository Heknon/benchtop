---
title: Exchanges and bindings
summary: Publish to an exchange and let bindings decide which queues get a copy.
kind: code
minutes: 8
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_binding.beam"
- "api:/api/bindings/{vhost}"
concepts: [exchange-types, bindings]
assumes: [Your first message]
runtime: {timeout: 20}
checks:
- id: exchange
  type: exchange
  title: A durable direct exchange named `events` exists
  where: {name: events, type: direct, durable: true}
  hint: "`channel.exchange_declare('events', exchange_type='direct', durable=True)`."
- id: invoices-binding
  type: binding
  title: "`invoices` is bound to `events` with key `invoice`"
  where: {source: events, destination: invoices, routing_key: invoice}
  routes: {key: invoice, to: invoices}
- id: emails-bindings
  type: binding
  title: "`emails` is bound to `events` twice: `invoice` and `signup`"
  where: {source: events, destination: emails}
  count: {min: 2, max: 2}
  hint: A queue can have several bindings to the same exchange, one per routing key it wants.
- id: invoices-got
  type: messages
  title: "`invoices` holds exactly the 5 invoice events"
  queue: invoices
  where: {routing_key: invoice}
  count: {min: 5, max: 5}
  hint: Only messages published with key `invoice` should reach `invoices`.
- id: invoices-only
  type: messages
  title: "...and nothing else"
  queue: invoices
  count: {max: 5}
  hint: "`invoices` got messages with other keys. Check its bindings: a direct exchange compares the whole key."
- id: emails-got
  type: messages
  title: "`emails` holds the 5 invoices and the 3 signups, 8 in all"
  queue: emails
  count: {min: 8, max: 8}
  hint: "`emails` needs one binding for `invoice` and one for `signup`. `refund` should go nowhere."
- id: published
  type: stats
  title: All 10 events were published to the exchange
  published: {min: 10, max: 10}
hints:
- "Declare the exchange, then the queues, then `channel.queue_bind(queue, 'events', routing_key=...)` for each binding."
- "`emails` needs two `queue_bind` calls: one with `invoice`, one with `signup`."
- "Publish with `exchange='events'`: the publisher names the exchange and a key, never a queue."
---

In the previous lesson you published through the **default exchange**, which
routes straight to a queue with the same name. That works when one producer
talks to one known queue, but it breaks down quickly in a real system.

Suppose your checkout service emits an event whenever an invoice is created.
Today only the billing worker cares. Next month the email service wants a
copy too, and the month after that analytics wants one. If the checkout
service had to publish to `invoices`, `emails`, and `analytics` by name,
every new consumer would require changing and redeploying the producer.

### Decoupling with exchanges and bindings

AMQP solves this by splitting routing into two halves:

- The **publisher** sends a message to a named **exchange** with a
  **routing key** describing what happened (for example, `invoice`). It has
  no idea which queues exist.
- Each **consumer** declares its own queue and attaches **bindings** between
  the exchange and that queue, declaring which routing keys it wants.

```text
  publisher
     |  exchange: "events", key: "invoice"
     v
  [ events (direct) ]
     |-- binding "invoice" --> [ invoices ]
     |-- binding "invoice" --> [ emails ]
     +-- binding "signup"  --> [ emails ]
```

A **direct** exchange compares the message's routing key against each
binding key for an **exact match**:

- If **multiple queues** are bound with `invoice`, every matching queue gets
  its own independent copy of the message.
- A single queue can have **multiple bindings** to the same exchange (here,
  `emails` binds both `invoice` and `signup`).
- If **no binding** matches the routing key, the exchange **silently drops**
  the message.

> [!WARNING]
> Silent drops are a classic RabbitMQ footgun. If a publisher sends key
> `refund` and no queue is bound to `refund`, RabbitMQ raises no error—the
> message simply vanishes. Later, in *Messages that go nowhere*, you will
> learn how to catch unroutable messages instead of losing them.

### Declaring and binding in Pika

Declarations are idempotent—if the exchange or queue already exists with the
same settings, RabbitMQ leaves it alone:

```python
channel.exchange_declare("events", exchange_type="direct", durable=True)
channel.queue_declare("invoices", durable=True)
channel.queue_bind(queue="invoices", exchange="events", routing_key="invoice")
```

When publishing, pass `exchange="events"` instead of `""`.

## Try it

The starter publishes ten events—5 `invoice`, 3 `signup`, and 2 `refund`—but
currently sends them to the default exchange (`""`) and declares nothing.

Update it to:

1. Declare a durable **direct** exchange named `events`.
2. Declare two durable queues: `invoices` and `emails`.
3. Bind them so `invoices` receives only `invoice` events, `emails` receives
   both `invoice` and `signup` events, and `refund` events are dropped.
4. Change `basic_publish` to target `exchange="events"`.

Do **not** consume the messages: when your script finishes, the lab inspects
what landed in each queue.

> [!TIP]
> After clicking **Run**, open the run's vhost in the Management UI (linked
> in the **Broker** tab) and click the `events` exchange. Its **Bindings**
> panel shows the exact routing table your code built.

