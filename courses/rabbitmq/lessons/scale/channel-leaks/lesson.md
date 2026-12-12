---
title: Channel leaks
summary: A handler that opens a channel per request and never closes it runs out of channels.
kind: code
minutes: 7
sources:
- "metric:rabbitmq_channels"
- "metric:rabbitmq_connection_channels"
concepts: [channel-leaks]
assumes: [One connection, many channels]
runtime: {timeout: 20}
broker: {drain: []}
checks:
- id: finished
  type: exit
  title: The program handles all 3,000 requests and exits cleanly
  hint: Read the error in the output. Channels are numbered per connection, and the numbers ran out.
- id: published
  type: stats
  title: Every request published its audit event (3,000)
  published: {min: 3000, max: 3000}
- id: queued
  type: stats
  title: Every audit event was routed to a queue
  unroutable_dropped: {max: 0}
- id: channels
  type: events
  title: The program opened at most two channels
  event: channel.created
  count: {max: 2}
  noun: channels
  hint: Create one channel next to the connection and reuse it for every request.
hints:
- The connection allows 2,047 channels (`channel_max`). The handler opens one per request and keeps it.
- "Create one channel next to the connection and use it in `handle_request`."
- "Closing the channel at the end of each request also stops the leak, but every request then pays for `channel.open` and `channel.close`: two round trips. Reuse it."
---

A **channel** is a lightweight virtual session multiplexed over a single
TCP connection. Because channels are much cheaper than connections, it is
easy to treat them as disposable—until a service quietly leaks them and
crashes hours after a deploy.

## Why channels aren't free

On the broker, every open channel is a dedicated Erlang process holding
its own state: prefetch limits, unacknowledged delivery table, publisher
confirm sequence numbers, and a statistics entry emitted to the management
database on every collection interval. It also occupies a numbered slot in
the connection's channel table.

During the AMQP handshake, client and broker negotiate **`channel_max`**—
**2,047** by default on RabbitMQ 3.13.

```text
Leaking handler (opens a channel per request, never closes):
  req 1 ──▶ ch #1  (kept open)
  req 2 ──▶ ch #2  (kept open)
  ...
  req 2048 ──▶ CRASH: channel_max (2047) exceeded!

Reused channel (opened once at startup):
  req 1..3000 ──▶ ch #1 ──▶ basic.publish (0 extra RTTs)
```

A leak looks harmless in development and staging where tests only send a
few dozen requests. In production, the connection runs out of channel IDs
hours or days later, failing abruptly inside whatever unrelated request
happens to be #2,048.

> [!TIP]
> Closing the channel at the end of every request stops the leak, but it
> still hurts throughput: every request pays two extra network round trips
> (`channel.open`/`open-ok` and `channel.close`/`close-ok`) plus Erlang
> process setup and teardown. Create a channel once and reuse it.

## How to spot a channel leak in production

- `rabbitmq_channels` climbs steadily on a node while
  `rabbitmq_connections` stays flat—the channels-to-connections ratio
  should remain small and constant.
- In the Management UI (*Connections* tab, *Channels* column), one
  client connection shows hundreds or thousands of open channels.
- Node memory creeps upward over hours with no message backlog to explain
  it.

## Try it

In the starter code, `handle_request` simulates a web handler serving
3,000 requests. Each request opens a fresh channel to publish one audit
event and never closes it. Run the starter first and read the error when
it hits `channel_max`.

Fix the code so it opens **one** channel next to the connection and reuses
it for every call to `handle_request`. The checks verify all 3,000 events
were published and that at most two `channel.created` events occurred.

> [!NOTE]
> pika's `BlockingConnection` and its channels are not thread-safe. In a
> multi-threaded web server, give each worker thread its own long-lived
> connection and channel (or borrow them from a small pool), rather than
> sharing one channel across threads or opening one per request.
