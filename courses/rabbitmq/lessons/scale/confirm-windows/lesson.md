---
title: Confirms without the wait
summary: Keep hundreds of confirms in flight instead of waiting for each one.
kind: code
minutes: 10
sources:
- "metric:rabbitmq_channel_messages_unconfirmed"
- "metric:rabbitmq_global_messages_confirmed_total"
concepts: [confirm-throughput, publisher-confirms]
assumes: [Publisher confirms]
runtime: {timeout: 8}
broker: {drain: []}
checks:
- id: finished
  type: exit
  title: The program publishes and confirms 20,000 messages within 8 seconds
  hint: With one confirm outstanding, every message costs a full round trip. Widen the window.
- id: confirmed
  type: output
  title: Your publisher counted 20,000 confirms
  regex: '^confirmed 20000, '
  hint: Keep publishing until every message is confirmed, retrying any nack, and leave the final `print` as it is.
- id: published
  type: stats
  title: Nothing was published twice unless the broker nacked it
  published: {min: 20000, max: 20100}
  hint: Publish each sequence number once; republish only what was nacked.
- id: queue
  type: queue
  title: The `events` queue is durable
  where: {name: events, durable: true}
- id: persistent
  type: stats
  title: Every message was published persistent and routed to a queue
  persistent_published: {min: 20000}
  unroutable_dropped: {max: 0}
hints:
- "Raise `WINDOW` to a few hundred. Then run it: it stalls. Work out which confirms it is still waiting for."
- "A confirm with `multiple=True` covers every outstanding tag up to `delivery_tag`, not just that one."
- "`tags = [t for t in self.outstanding if t <= m.delivery_tag] if m.multiple else [m.delivery_tag]`"
---

A **publisher confirm** is the broker's receipt that it has taken
responsibility for a message—routed it, and for a persistent message in a
durable queue, flushed it to disk (and any mirrors). Confirms prevent
silent loss, but *how* you wait for them decides whether a single
publisher manages 1,000 msg/s or 50,000 msg/s.

## The stop-and-wait bottleneck

If a publisher sends one message and blocks until its confirm comes back,
every message pays a full network round trip plus the broker's disk sync
interval. By Little's Law, a publisher's ceiling is:

```text
max rate = window ÷ (RTT + broker disk batching time)
```

With a window of 1 and just 1 ms of round-trip and disk latency, you cap
out at 1,000 msg/s—no matter how fast the cluster is. Both your app and
the broker spend most of their time waiting on the wire.

## Pipelining with a confirm window

The fix is a **confirm window**: keep up to *N* publishes in flight at
once, and send the next message as confirms arrive.

```text
WINDOW = 1 (stop-and-wait):
  pub 1 ─▶ [broker] ─▶ ack 1 ─▶ pub 2 ─▶ [broker] ─▶ ack 2

WINDOW = N (pipelined):
  pub 1, 2, 3 ... N ─▶ [broker]
                       [broker] ─▶ ack (tag=N, multiple)
```

On a confirm-mode channel, RabbitMQ numbers every publish sequentially
starting at `1, 2, 3...` (its **delivery tag**). To avoid sending one
confirm frame per message, the broker batches them:

- **`basic.ack` with `multiple=true`** and `delivery_tag=812` means
  *every* outstanding publish with tag `<= 812` is safely confirmed.
- **`basic.ack` with `multiple=false`** confirms only that single tag.
- **`basic.nack`** means the broker could not accept those messages (an
  internal error, or a queue at its length limit with `reject-publish`).
  The publisher must retry them, and each retry receives a fresh delivery
  tag.

> [!IMPORTANT]
> If you widen the window without handling `multiple=True`, your publisher
> will only remove `delivery_tag` from its outstanding map and leave all
> earlier tags stuck forever—filling the window and deadlocking the
> publisher.

## Sizing the window

To keep the pipe full, set the window above `target rate × RTT`. At
10,000 msg/s over a 5 ms network, 50 messages are in flight just on the
wire; a window of **200 to 500** covers most networks and absorbs disk
batching jitter. Going far higher (tens of thousands) yields diminishing
returns while increasing client RAM usage and the number of unconfirmed
messages you must republish if the connection drops.

On the broker, watch `rabbitmq_channel_messages_unconfirmed` (in-flight
confirms per channel) and `rabbitmq_global_messages_confirmed_total`
(confirm rate).

## Try it

The starter code is an asynchronous pika publisher (`SelectConnection`)
that publishes 20,000 persistent messages with `WINDOW = 1`. It is correct,
but too slow to finish inside the 8-second timeout.

1. Raise `WINDOW` to a few hundred so publishes pipeline instead of
   stalling on every round trip.
2. Update `on_confirm` to pop every outstanding tag `<= m.delivery_tag`
   when `m.multiple` is true, while still retrying any `Basic.Nack`.

> [!NOTE]
> pika's `BlockingConnection` waits synchronously for each confirm inside
> `basic_publish`, forcing a window of 1. High-throughput publishers use
> an asynchronous client—`SelectConnection` here, the Java client's
> confirm listener or batched `waitForConfirms`, or a wrapper around one.
