---
title: Your first message
summary: Declare a queue, publish ten messages to it, and consume them back.
kind: code
minutes: 6
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_exchange_type_direct.beam"
- "api:/api/queues/{vhost}"
concepts: [amqp-model, default-exchange, connections-channels]
assumes: [Python basics]
runtime: {timeout: 20}
checks:
- id: queue
  type: queue
  title: A durable queue named `hello` exists
  where: {name: hello, durable: true}
- id: published
  type: stats
  title: Ten messages were published
  published: {min: 10, max: 10}
  hint: Publish exactly ten, one per `basic_publish` call.
- id: consumed
  type: stats
  title: All ten were delivered back to your consumer
  delivered: {min: 10}
  hint: Consume from `hello` with `basic_consume` and `start_consuming()`.
- id: acked
  type: events
  title: Your consumer used manual acks
  event: consumer.created
  where: {queue: hello, ack_required: true}
  hint: Leave `auto_ack` at its default (False) and call `basic_ack` yourself.
- id: empty
  type: messages
  title: Every message was acked, so the queue is empty when your program ends
  queue: hello
  count: {max: 0}
  hint: A message you received but never acked goes back to the queue when your connection closes.
- id: one-connection
  type: events
  title: Your program opened one connection
  event: connection.created
  count: {max: 1}
  noun: connections
  hint: Open one connection and reuse it for publishing and consuming.
hints:
- "`channel.queue_declare(queue='hello', durable=True)` creates the queue if it isn't there."
- "Publish with `channel.basic_publish(exchange='', routing_key='hello', body=...)`: the default exchange routes by queue name."
- "Consume with `channel.basic_consume('hello', on_message)` and `channel.start_consuming()`; stop after ten with `channel.stop_consuming()`."
---

Before writing code, it helps to see the four moving parts of AMQP and why
RabbitMQ separates them.

### Connections and channels

Your application opens a single **connection**—a long-lived TCP socket to
the broker. Opening a TCP connection is expensive, so instead of opening one
per thread or per task, RabbitMQ multiplexes lightweight **channels** inside
that one connection. Almost every API call you make (declaring queues,
publishing, consuming, acknowledging) happens on a channel.

### Exchanges, routing keys, and queues

A core RabbitMQ rule surprises many newcomers: **a publisher never sends a
message directly to a queue.** It always publishes to an **exchange** with a
**routing key** (a short string label), and the exchange routes the message
into zero or more queues.

```text
  producer --(key: "hello")--> [ "" default ]
                                      |
                                      v
  consumer <---(push msg)--- [ queue: hello ]
     |                                ^
     +---------(basic_ack)------------+
```

So why does the "hello world" snippet below look like it publishes straight
to a queue? Every vhost includes a built-in, nameless **default exchange**
(`""`). It automatically routes every message to the queue whose name equals
the routing key. You will move to named exchanges in the next lesson, but
the default exchange is a handy shortcut for simple point-to-point tests.

```python
import os, pika

conn = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
ch = conn.channel()
ch.queue_declare(queue="hello", durable=True)
ch.basic_publish(exchange="", routing_key="hello", body=b"hi")
```

### Push consumption and manual acks

Rather than polling the broker in a loop, a consumer registers a callback
with `basic_consume` and enters `start_consuming()`. The broker **pushes**
messages to your callback as they arrive:

```python
def on_message(ch, method, properties, body):
    # process body (bytes), then tell the broker it can delete the message
    ch.basic_ack(delivery_tag=method.delivery_tag)

ch.basic_consume(queue="hello", on_message_callback=on_message)
ch.start_consuming()
```

Notice the callback's four arguments: the channel `ch`, delivery metadata
`method` (which carries the `delivery_tag` identifying this delivery),
message `properties`, and the raw `body` bytes. Until you call `basic_ack`,
the message stays **unacked** on the broker—if your process crashes before
acking, RabbitMQ puts the message back in the queue instead of losing it.

Because `start_consuming()` blocks forever waiting for more messages, a
short-lived script must call `ch.stop_consuming()` once it has processed
everything it expects.

> [!NOTE]
> `durable=True` means the queue *definition* survives a broker restart. It
> does not make the *messages* inside it survive a restart—that requires a
> second setting on each message, covered later in *Durable queues and
> persistent messages*.

## Try it

The starter opens one connection and one channel, then leaves three `TODO`s:

1. Declare a durable queue named `hello`.
2. Publish **ten** messages to it through the default exchange (`""`).
3. Consume all ten messages with manual acks (the default `auto_ack=False`),
   ack each one using `method.delivery_tag`, and call `stop_consuming()`
   after the tenth message so the program exits cleanly.

Every time you click **Run**, the lab provisions a fresh, isolated vhost on
a real three-node cluster and points `AMQP_URL` at it. After the run
finishes, inspect the **Broker** tab to see the queue you declared and the
message stats recorded by the cluster.

