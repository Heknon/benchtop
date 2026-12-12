---
title: What redelivered tells you
summary: Read the redelivered flag and the redelivery rate correctly, and know what at-least-once means for your code.
kind: quiz
minutes: 5
sources:
- "metric:rabbitmq_global_messages_redelivered_total"
- "metric:rabbitmq_global_messages_get_empty_total"
concepts: [redelivery, at-least-once, basic-get]
assumes: [Manual acks survive a crash]
quiz:
  questions:
  - id: flag
    prompt: Your consumer receives a message with `redelivered=True`. What do you know for certain?
    options:
    - {id: maybe, label: "It was delivered before, to this or another consumer, and not acked; it may or may not have been processed"}
    - {id: failed, label: "Processing it failed last time"}
    - {id: processed, label: "It was already processed and acked once, so it can be skipped"}
    - {id: publisher, label: "The publisher sent it twice"}
    answer: maybe
    explanation: >-
      The flag means "delivered before without an ack". The previous consumer
      may have crashed before doing anything, or after doing everything but
      the ack. Skipping redelivered messages loses work; reprocessing them
      blindly may do it twice. Only an idempotent consumer is safe either way.
  - id: not-flagged
    prompt: Can a message your consumer already processed arrive again with `redelivered=False`?
    options:
    - {id: again, label: "Yes: if the publisher retried after a lost confirm, the broker sees two separate messages"}
    - {id: never, label: "No: the broker always flags a second delivery"}
    - {id: mirror, label: "Only on mirrored queues"}
    - {id: quorum, label: "Only on quorum queues"}
    answer: again
    explanation: >-
      The flag only covers redeliveries by the broker. A publisher that
      didn't get a confirm (connection dropped) and republished creates a
      new message with the same content. Deduplicate on `message_id`, not on
      the flag.
  - id: storm
    prompt: "The redelivery rate on a queue equals its delivery rate, and the queue depth is flat. What is most likely happening?"
    options:
    - {id: loop, label: "Consumers nack with requeue=true on every failure; the same messages loop"}
    - {id: healthy, label: "Normal at-least-once behaviour under load"}
    - {id: network, label: "Network packet loss between client and broker"}
    - {id: confirms, label: "Publishers are retrying unconfirmed publishes"}
    answer: loop
    explanation: >-
      When almost every delivery is a redelivery, messages aren't leaving
      the queue. That's a requeue loop: usually a poison message, or a
      downstream that's down and a consumer that requeues instantly.
  - id: get
    prompt: "A reporting job polls with `basic.get` in a tight loop, getting `get-empty` thousands of times a second. What's the problem?"
    options:
    - {id: polling, label: "Each empty get is a round trip the broker must serve; push consumers (basic.consume) cost nothing while idle"}
    - {id: none, label: "None: basic.get is the efficient way to read in batches"}
    - {id: unacked, label: "basic.get leaves messages unacked forever"}
    - {id: order, label: "basic.get delivers messages out of order"}
    answer: polling
    explanation: >-
      `basic.get` is a synchronous request per message. Polling an empty
      queue burns CPU on both sides; `rabbitmq_global_messages_get_empty_total`
      climbing fast is the tell. Use `basic.consume` with a prefetch.
  - id: unacked-forever
    prompt: "A consumer has had 500 messages unacked for two hours but is still connected. What does RabbitMQ 3.13 do?"
    options:
    - {id: timeout, label: "After the consumer timeout (30 minutes by default), it closes the channel and requeues the messages"}
    - {id: nothing, label: "Nothing: unacked messages stay with the consumer as long as the connection is open"}
    - {id: redeliver, label: "Redelivers them to other consumers while keeping the original delivery open"}
    - {id: drop, label: "Drops them"}
    answer: timeout
    explanation: >-
      Since 3.8, `consumer_timeout` (default 30 minutes) closes a channel
      with `PRECONDITION_FAILED` if a delivery isn't acked in time, and its
      unacked messages are requeued. Long-running jobs need a higher timeout
      or a different design.
---

At-least-once delivery means duplicate deliveries are not an edge case—they
are a normal part of running a distributed queue. Before taking the quiz,
make sure you understand five behaviors that trip up engineers in production.

### 1. What `redelivered=True` actually guarantees

When RabbitMQ delivers a message that it previously delivered without
receiving an `ack`—because the consumer's channel closed, it nacked with
`requeue=True`, or it timed out—the broker sets `method.redelivered = True`.

Crucially, **the broker cannot know whether the previous consumer finished
the work before dying:**

```text
  Consumer 1 crashed...
   case A: BEFORE doing work   --> skipping loses the job
   case B: AFTER work, no ack  --> reprocessing runs it twice
```

Because both cases look identical (`redelivered=True`), neither skipping
redelivered messages nor blindly reprocessing them is safe on its own. Your
consumer must be **idempotent**.

### 2. Duplicates can arrive with `redelivered=False`

The `redelivered` flag only tracks **broker-side** redeliveries. If a
**publisher** sends a message, loses its connection before receiving a
publisher confirm, and retries, RabbitMQ sees two completely separate
messages—and delivers the duplicate with `redelivered=False`. Always
deduplicate using an application-level `message_id`, never the `redelivered`
flag.

### 3. Spotting a redelivery storm

The broker exposes redeliveries via `rabbitmq_global_messages_redelivered_total`.
A trickle of redeliveries is normal during deploys and pod restarts. When
the **redelivery rate equals the delivery rate** while queue depth stays
flat, messages aren't actually leaving the queue: consumers are stuck in a
`requeue=True` loop on poison messages or a broken downstream dependency.

### 4. Push (`basic.consume`) vs. polling (`basic.get`)

AMQP also offers `basic.get`, a synchronous pull that fetches at most one
message per round trip (or returns `basic.get-empty`). Polling an empty
queue with `basic.get` in a tight loop burns CPU on both client and broker
serving thousands of empty round trips per second—a climbing
`rabbitmq_global_messages_get_empty_total` metric is the giveaway. Always
use push-based `basic.consume` with a prefetch, which costs nothing while
the queue is idle.

### 5. `consumer_timeout`: unacked messages don't live forever

What if a consumer stays connected but hangs and never acks its messages?
Since RabbitMQ 3.8 (including 3.13), the broker enforces **`consumer_timeout`**
(default **30 minutes**). If an unacked delivery exceeds that limit,
RabbitMQ closes the channel with `PRECONDITION_FAILED` and requeues its
unacked messages so another worker can pick them up. Jobs that legitimately
run longer than 30 minutes need a higher timeout or a different design.

Now test your intuition on the five scenarios below.

