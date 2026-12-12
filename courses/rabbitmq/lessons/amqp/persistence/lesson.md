---
title: Durable queues and persistent messages
summary: Make a queue and its messages survive a broker restart; it takes two settings, not one.
kind: code
minutes: 8
sources:
- "course/evidence/node_failure.plain.out"
- "metric:rabbitmq_queue_messages_persistent"
concepts: [persistence, queue-flags]
assumes: [Your first message]
runtime: {timeout: 20}
checks:
- id: durable
  type: queue
  title: "`payments` is a durable queue"
  where: {name: payments, durable: true}
  hint: "`queue_declare('payments', durable=True)`. A non-durable queue is deleted when its node restarts, messages and all."
- id: not-auto-delete
  type: queue
  title: ...that isn't deleted when its last consumer goes away
  where: {name: payments, auto_delete: false, exclusive: false}
- id: persistent-published
  type: stats
  title: All 25 payments were published as persistent
  persistent_published: {min: 25}
  hint: "Set `delivery_mode=2` (`pika.DeliveryMode.Persistent`) on every message. A durable queue keeps only persistent messages across a restart."
- id: persistent-stored
  type: messages
  title: "`payments` holds 25 persistent messages"
  queue: payments
  where: {properties: {delivery_mode: 2}}
  count: {min: 25, max: 25}
hints:
- "Durability is two settings: `durable=True` on the queue declaration, and `delivery_mode=2` on each message."
- "`properties=pika.BasicProperties(delivery_mode=pika.DeliveryMode.Persistent)`."
---

If a RabbitMQ node restarts—for an upgrade, a crash, or a host reboot—what
comes back? One of the most common mistakes in RabbitMQ deployments is
setting `durable=True` on a queue and assuming its messages are safe on
disk. They aren't.

### Survival takes two settings (plus confirms)

RabbitMQ separates the durability of the **queue definition** from the
persistence of **each individual message**:

| Queue setting | Message `delivery_mode` | After a broker restart |
|---|---|---|
| `durable=True` | `2` (persistent) | Queue **and** messages come back |
| `durable=True` | `1` (transient — the default in most clients) | Queue comes back, **completely empty** |
| `durable=False` | `1` or `2` | Queue **and** all its messages are gone |

```text
  durable=True         (queue definition saved to disk)
  + delivery_mode=2    (message payload written to disk)
  + confirm_delivery() (waits until disk write finishes)
  ----------------------------------------------------------
  = survives a broker restart
```

Also leave `auto_delete=False` and `exclusive=False` (their defaults) on
long-lived queues: an `auto_delete` queue is removed when its last consumer
disconnects, and an `exclusive` queue is deleted as soon as the declaring
connection closes.

### Why isn't everything persistent by default?

Persistence costs disk I/O. A classic queue writes persistent messages to
its message store on disk (very small messages are embedded directly in the
queue index), and confirming them waits for disk flushes. At tens of
thousands of messages per second, disk throughput and fsync latency are
usually the first bottleneck you hit.

That's why AMQP lets you choose per message: ephemeral telemetry or cache
hints that will be superseded in a second can stay transient (`1`) for
speed, while orders, invoices, and payments must be persistent (`2`).

### Setting both in Pika

```python
channel.queue_declare("payments", durable=True)
props = pika.BasicProperties(
    message_id="pay-1",
    content_type="application/json",
    delivery_mode=pika.DeliveryMode.Persistent,  # integer 2
)
```

> [!NOTE]
> `durable`, `exclusive`, and `auto_delete` are fixed at creation time. You
> cannot flip a non-durable queue to durable in place—you have to delete and
> recreate it (or migrate to a new queue). Here, the lab provisions a fresh
> vhost on every run.

## Try it

The starter already enables `channel.confirm_delivery()`, declares queue
`payments`, and publishes 25 payment messages—but forgets both durability
settings.

Update the two `TODO`s so that:

1. `payments` is declared with `durable=True`.
2. Every published message sets `delivery_mode=pika.DeliveryMode.Persistent`
   (or `2`) in its `BasicProperties`.

Click **Run** and verify that `payments` is durable and holds all 25
persistent messages.

