---
title: Connection churn
summary: Stop opening a connection per message, and watch the rate go up by two orders of magnitude.
kind: code
minutes: 8
sources:
- "metric:rabbitmq_connections_opened_total"
concepts: [connection-churn]
assumes: [One connection, many channels]
runtime: {timeout: 8}
broker: {drain: []}
checks:
- id: finished
  type: exit
  title: The program publishes all 2,000 events within 8 seconds
  hint: If it was stopped for running too long, it's spending its time opening connections, not publishing.
- id: published
  type: stats
  title: All 2,000 events were published
  published: {min: 2000, max: 2000}
  hint: Publish each event exactly once.
- id: queued
  type: stats
  title: Every event was routed to a queue
  unroutable_dropped: {max: 0}
  hint: Declare the `events` queue before publishing, and publish to it through the default exchange.
- id: connections
  type: events
  title: The program opened at most two connections
  event: connection.created
  count: {max: 2}
  noun: connections
  hint: Open one connection before the loop and publish every event through it.
hints:
- Move `pika.BlockingConnection(...)` and `connection.channel()` out of `publish_event`.
- "Keep one module-level connection and channel; `publish_event` only calls `basic_publish`."
- Close the connection once, after the loop.
---

Opening an AMQP connection is by far the most expensive operation a client
performs. Publishing a message on an already-open channel is a single
asynchronous frame with zero round trips; opening and closing a connection
around that publish turns one frame into a multi-step protocol
conversation.

## What one connection actually costs

Every time a client connects, publishes one message, and disconnects, the
wire and the broker pay for all of this:

```text
Per-message connection (many RTTs + Erlang process churn):
  TCP SYN/ACK ─▶ AMQP header ─▶ start/auth ─▶ tune ─▶ open
  ─▶ channel.open ─▶ basic.publish ─▶ close ─▶ TCP FIN

Reused connection (0 RTTs per message):
  [open once] ─▶ publish, publish, publish, publish...
```

On the broker, each new connection runs authentication against the user
database, allocates TCP buffers, spawns multiple Erlang processes (reader,
writer, channel, heartbeat timers), and emits `connection.created` and
`connection.closed` events. Closing it repeats another handshake round
trip.

## Why it slips into production

Connection-per-message code almost always starts innocently—as a one-off
script or a web request handler written to "connect, publish, close." It
passes unit tests and looks fine at 5 requests a second. At a few hundred
messages a second, broker CPU spikes on authentication and socket setup;
at 50,000 msg/s, the node spends its entire CPU budget accepting
connections instead of routing messages.

In production, connection churn leaves three unmistakable fingerprints:

- `rabbitmq_connections_opened_total` and
  `rabbitmq_connections_closed_total` climb rapidly in lockstep while
  current `rabbitmq_connections` stays flat.
- High CPU on a single node (usually the first node in the client's
  address list) even when message throughput looks modest.
- Connections from the same client appearing and vanishing in the
  management UI faster than the page refreshes.

## Try it

In the starter code, `publish_event` is called 2,000 times. Each call
opens a fresh `BlockingConnection` and channel, publishes a single event,
and closes the connection. Run it first and watch it hit the 8-second
timeout long before reaching 2,000.

Refactor the script so it opens **one** connection and **one** channel
before the loop, reuses them for all 2,000 calls to `publish_event`, and
closes the connection once at the end. The checks verify both the message
count and that at most two `connection.created` events occurred on your
vhost.

> [!NOTE]
> One long-lived connection per process (or per thread, since pika's
> `BlockingConnection` is not thread-safe) is the standard pattern.
> Long-lived connections need heartbeats and reconnect handling, covered
> in the reliability track; connection pools in web frameworks exist
> specifically to keep handshakes out of the request path.
