---
title: One connection, many channels
summary: Stop opening a connection per message; open one and reuse it.
kind: code
minutes: 8
sources:
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#channel_max"
- "metric:rabbitmq_connections_opened_total"
concepts: [connections-channels, channel-leaks]
assumes: [Your first message]
runtime: {timeout: 30}
broker:
  setup:
    queues:
    - {name: work}
checks:
- id: delivered
  type: messages
  title: All 200 tasks are in `work`
  queue: work
  count: {min: 200, max: 200}
- id: published
  type: stats
  title: 200 publishes
  published: {min: 200, max: 200}
- id: one-connection
  type: events
  title: Your program opened one connection
  event: connection.created
  count: {max: 1}
  noun: connections
  hint: >-
    Open the connection once, before the loop, and publish every message on
    it. Each new connection is a TCP handshake, an AMQP handshake and an
    authentication on the broker.
- id: few-channels
  type: events
  title: ...and at most two channels
  event: channel.created
  count: {max: 2}
  noun: channels
  hint: Open one channel per thread and keep it. A channel per message is cheaper than a connection per message, but still churn.
hints:
- "Move `pika.BlockingConnection(...)` and `connection.channel()` above the loop."
- "Close the connection once, after the loop."
---

Every RabbitMQ client works with two layered abstractions: **connections**
and **channels**. Understanding why both exist prevents one of the most
common performance killers in production clusters.

### What a connection actually costs

A **connection** is a full TCP socket, plus TLS negotiation (in production),
an AMQP protocol handshake, authentication, and vhost checks. Opening one
takes several network round trips for the client and allocates sockets,
memory, and Erlang processes on the broker.

A **channel** is a lightweight virtual session multiplexed inside an
existing TCP connection. AMQP tags every frame on the wire with a channel
number, so dozens of independent threads or tasks can share one socket:

```text
  Your process                      RabbitMQ node
  +------------------------+        +-------------------+
  | Thread A -> Channel 1 -+========+-> Channel 1       |
  | Thread B -> Channel 2 -+  1 TCP +-> Channel 2       |
  | Thread C -> Channel 3 -+========+-> Channel 3       |
  +------------------------+ socket +-------------------+
```

### The three rules production clients follow

1. **Keep one long-lived connection per process**—or **two**: one dedicated
   to publishing and one to consuming. Why separate them? If RabbitMQ hits a
   memory or disk alarm, it throttles publishing connections using TCP
   backpressure. If your consumer shares that same connection, it gets
   throttled too and cannot drain the queue to clear the alarm.
2. **Use one long-lived channel per thread.** Channels are **not
   thread-safe**: two threads writing frames to the same channel simultaneously
   corrupt the AMQP stream. Open a channel per thread and keep it open—opening
   and closing a channel per message is cheaper than a connection, but still
   adds unnecessary round trips and broker churn.
3. **Never open a connection per message.** At 1,000 messages/second, a
   connection-per-message loop forces 1,000 TCP + AMQP handshakes per second.
   The broker's CPU gets buried in accepting and tearing down connections
   instead of routing messages.

> [!WARNING]
> **Connection churn** is one of the first things operators check on a "hot"
> RabbitMQ node. Watch the `rabbitmq_connections_opened_total` metric: in a
> healthy system it climbs during deploys and stays nearly flat in steady
> state. A steady climb means some service is reconnecting on every request.

## Try it

The lab has pre-declared queue `work`. The starter publishes 200 tasks—but
it opens a brand-new connection and channel *inside* the loop for every
single message.

Click **Run** once as-is to see how slow it is and watch the connection and
channel checks fail. Then refactor the script so it opens **one connection**
and **one channel** before the loop, reuses them for all 200 publishes, and
closes the connection once after the loop finishes.

