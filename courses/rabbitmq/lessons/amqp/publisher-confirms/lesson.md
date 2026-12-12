---
title: Publisher confirms
summary: Find out whether the broker actually took each message, and do something about the ones it refused.
kind: code
minutes: 8
sources:
- "metric:rabbitmq_global_messages_confirmed_total"
- "course/evidence/node_failure.plain.out"
concepts: [publisher-confirms]
assumes: [Your first message]
runtime: {timeout: 30}
broker:
  setup:
    queues:
    - {name: orders, arguments: {x-max-length: 10, x-overflow: reject-publish}}
    - {name: overflow}
checks:
- id: published
  type: stats
  title: 30 orders were published to `orders`
  published: {min: 30}
- id: kept
  type: messages
  title: "`orders` holds the 10 it accepted"
  queue: orders
  count: {min: 10, max: 10}
- id: confirm-mode
  type: output
  title: "Your program reports 20 nacked orders"
  regex: "(?i)nacked:?\\s*20\\b"
- id: rescued
  type: messages
  title: "The 20 refused orders were republished to `overflow`, none lost"
  queue: overflow
  where: {properties: {message_id: "~^ord-(1[1-9]|2[0-9]|30)$"}}
  count: {min: 20, max: 20}
  hint: >-
    Without confirms, `basic_publish` returns as soon as the bytes are
    written to the socket, so the program can't tell which orders the queue
    refused. Put the channel in confirm mode; then a refused publish raises
    `pika.exceptions.NackError`, and you can send that order to `overflow`.
hints:
- "`channel.confirm_delivery()` once, after opening the channel."
- "In confirm mode, `basic_publish` waits for the broker's answer and raises `NackError` if it refused the message."
- "Catch `pika.exceptions.NackError`, count it, and publish the same body and properties to `overflow`."
---

By default, `basic_publish` is **fire-and-forget**: it returns the instant
Pika writes the message bytes into your local OS socket buffer. At that
moment, your application has no idea whether the message ever reached the
broker—the TCP connection could drop in flight, the node could crash before
writing to disk, or the target queue could refuse the message.

### How publisher confirms work

**Publisher confirms** turn publishing into a two-way conversation. Once you
enable confirm mode on a channel, RabbitMQ sends an explicit verdict for
every published message:

```text
  publisher --(basic_publish)--> [ RabbitMQ ]
      ^                                |
      +---- basic.ack  (accepted) -----+
      +---- basic.nack (refused) ------+
```

- **`ack`**: RabbitMQ has taken responsibility for the message. For a
  persistent message routed to a durable queue, `ack` means the message has
  been written to disk (and replicated to mirrors or quorum followers).
- **`nack`**: RabbitMQ could not accept the message—for example, because a
  bounded queue is full and configured with `x-overflow: reject-publish`, or
  because of an internal broker error.

What you do on a `nack` is a business decision: retry later, route to an
overflow queue, write to a fallback store, or alert. What is never
acceptable for important data is silently assuming the publish succeeded.

### Using confirms in Pika

Call `channel.confirm_delivery()` once right after opening the channel. On
Pika's `BlockingChannel`, every subsequent `basic_publish` waits for the
broker's `ack` or `nack`—and raises `pika.exceptions.NackError` if the
broker refuses the message:

```python
channel.confirm_delivery()

try:
    channel.basic_publish(exchange="", routing_key="orders", body=body, properties=props)
except pika.exceptions.NackError:
    # the broker refused this message; handle or reroute it
    ...
```

> [!NOTE]
> Waiting synchronously for one confirm per publish limits throughput to
> roughly `1 / RTT` messages per second on a single channel (which is what
> Pika's `BlockingChannel` does). High-throughput publishers use
> asynchronous confirms with a sliding window of unconfirmed messages in
> flight—covered in the *Throughput* module.

## Try it

The lab has declared two queues:

- `orders`, capped at 10 messages with `x-max-length: 10` and
  `x-overflow: reject-publish` (so message 11 onward is **nacked**),
- `overflow`, with no limit.

The starter publishes 30 orders to `orders` without confirms, so it prints
`nacked: 0` while 20 orders silently vanish.

Update the starter to:

1. Put the channel in confirm mode with `channel.confirm_delivery()`.
2. Catch `pika.exceptions.NackError` around the publish to `orders`,
   increment `nacked`, and republish each refused order—with its original
   `body` and `properties`—to the `overflow` queue.

Click **Run** and verify that `orders` holds 10, `overflow` holds the 20
refused orders, and your script prints `nacked: 20`.

