---
title: Guarantees end to end
summary: Decide which combination of confirms, persistence, mirroring and acks actually keeps an order safe.
kind: quiz
minutes: 6
sources:
- "course/evidence/node_failure.plain.out"
concepts: [at-least-once, publisher-confirms, manual-acks, persistence]
assumes: [Publisher confirms]
quiz:
  questions:
  - id: minimum
    prompt: >-
      An order must survive a broker node restart and a consumer crash. Which
      is the smallest set of settings that does it, on a 3.x classic queue?
    options:
    - {id: all, label: "Durable queue, persistent messages, publisher confirms, manual acks after processing"}
    - {id: durable, label: "A durable queue and manual acks"}
    - {id: confirms, label: "Publisher confirms and manual acks; persistence is implied by confirms"}
    - {id: mirrored, label: "A mirrored queue; mirroring replaces persistence"}
    answer: all
    explanation: >-
      Each setting covers a different gap. Durable keeps the queue, persistent
      keeps the message in it across a restart, confirms tell the publisher the
      broker has taken responsibility (for a persistent message, written to
      disk), and acking after processing makes the broker redeliver if the
      consumer dies. A durable queue holding transient messages comes back
      empty.
  - id: confirm-meaning
    prompt: The publisher got a confirm (`basic.ack`) for a persistent message routed to one durable queue. What does that tell it?
    options:
    - {id: taken, label: "The broker has the message and has written it to disk; the publisher can forget it"}
    - {id: consumed, label: "A consumer has received the message"}
    - {id: processed, label: "A consumer has processed and acked the message"}
    - {id: routed, label: "Only that the TCP write succeeded"}
    answer: taken
    explanation: >-
      A confirm is about the broker, not the consumer. It means the message is
      safe in RabbitMQ's hands. To know a consumer processed it, you need a
      reply or a downstream record.
  - id: down-node
    prompt: >-
      An unmirrored durable queue's home node is stopped. A publisher with
      confirms publishes to it. What does the publisher see? (This lab's
      evidence run did exactly this.)
    options:
    - {id: nack, label: "The message is nacked, so the publisher knows it wasn't taken"}
    - {id: ack, label: "The message is confirmed and stored on another node"}
    - {id: hang, label: "The publish blocks until the node returns"}
    - {id: notfound, label: "The channel is closed with NOT_FOUND"}
    answer: nack
    explanation: >-
      With the queue's process stopped, the broker can't take the message and
      nacks it. Declaring or consuming the queue meanwhile fails with
      `NOT_FOUND ... process is stopped by supervisor`. A publisher without
      confirms would have lost the message without noticing.
  - id: duplicates
    prompt: Your consumer acks after writing to the database. Which statement is true?
    options:
    - {id: atleast, label: "A message can be processed twice, if the consumer dies or the connection drops between the write and the ack"}
    - {id: exactly, label: "Each message is processed exactly once"}
    - {id: atmost, label: "A message can be lost, but never processed twice"}
    - {id: redelivered, label: "Duplicates are always marked `redelivered`, so skipping those is enough"}
    answer: atleast
    explanation: >-
      Ack-after-work is at-least-once. Deduplicate on a message id. The
      `redelivered` flag isn't enough: a publisher that retries after a lost
      confirm sends a fresh duplicate without it.
  - id: autoack
    prompt: A team turned on `auto_ack` to "get rid of the consumer timeouts". What did they trade?
    options:
    - {id: loss, label: "Messages are acked on delivery, so a crash loses everything in the consumer's buffer"}
    - {id: nothing, label: "Nothing: auto-ack is just faster manual acking"}
    - {id: dupes, label: "More duplicates, because the broker resends auto-acked messages"}
    - {id: order, label: "Ordering, but not safety"}
    answer: loss
    explanation: >-
      With auto-ack the broker forgets a message as soon as it sends it, and
      it also ignores prefetch, so the client can be flooded. Any crash loses
      all of it: at-most-once delivery. Fix the timeout with a smaller
      prefetch or a per-queue timeout instead.
  - id: mirroring
    prompt: Which failure does mirroring (`ha-mode`) protect against that persistence alone doesn't?
    options:
    - {id: availability, label: "Losing the queue's node for good, or for the length of an outage: a mirror on another node takes over"}
    - {id: restart, label: "A clean restart of the queue's node"}
    - {id: consumer, label: "A consumer crashing before it acks"}
    - {id: publisher, label: "A publisher crashing before it gets a confirm"}
    answer: availability
    explanation: >-
      Persistence brings messages back when the node comes back. Mirroring
      keeps the queue available while the node is down, and keeps the data if
      the node's disk is gone. Neither helps the publisher or consumer side:
      that's confirms and acks.
---

Reliability in RabbitMQ is not a single switch—it is a chain of four
independent handoffs. If any single link is missing, messages can still be
lost or duplicated, no matter how strongly the other links are configured.

```text
Publisher ──(1)──▶ Broker ──(2)──▶ Disk / Mirrors
                                        │
                                       (3)
                                        ▼
                                    Consumer ──(4)──▶ DB
```

## 1. Publisher to broker: confirms

A **publisher confirm** (`basic.ack`) tells the publisher that RabbitMQ has
taken responsibility for the message—and, for a persistent message routed to a
durable queue, that it has been written to disk. Confirms say *nothing* about
consumers: a confirmed message has not necessarily been delivered or processed
yet. Confirms also do not make messages persistent on their own.

Confirms are equally important when things go wrong. If an unmirrored durable
queue's home node is stopped, RabbitMQ cannot enqueue new messages for it and
replies with `basic.nack` (while declaring or consuming that queue fails with
`NOT_FOUND`). With confirms enabled, the publisher knows to retry; without
them, the publish silently disappears.

## 2. Inside the broker: durability, persistence, and mirroring

- **Durable queues + persistent messages** protect against a **node restart**.
  Both are required: a durable queue survives a restart, but if its messages
  were published as transient (`delivery_mode=1`), the queue comes back empty.
- **Mirroring** (`ha-mode` on 3.x, or quorum queues) protects against **node
  unavailability and permanent disk loss**. Persistence brings data back only
  when the same node returns; mirroring keeps the queue serving traffic while
  its home node is down because a replica on another node takes over. Neither
  replaces publisher confirms or consumer acks.

## 3. Broker to consumer: manual acks vs. `auto_ack`

Acking *after* your handler finishes gives **at-least-once** delivery: if the
consumer crashes mid-flight, RabbitMQ redelivers the unacked message. Turning
on `auto_ack`—for example, to silence consumer timeouts—flips to
**at-most-once** delivery. The broker deletes every message the instant it
hits the wire and ignores prefetch limits, so a crash loses everything
buffered in the client.

## 4. Consumer to downstream: idempotence

Because a crash or network drop between writing to your database and sending
`basic.ack` causes RabbitMQ to redeliver, your consumer must be **idempotent**
or deduplicate on a stable message ID. Do not rely on the `redelivered` flag
to filter duplicates: a publisher that retries after a lost confirm sends a
brand-new duplicate with `redelivered=False`.

## Quick reference

| Failure gap | Closed by |
|---|---|
| Message never reached broker, or queue rejected it | Publisher confirms + retry on nack/timeout |
| Broker node restarted with queued messages | Durable queue **and** persistent messages |
| Queue's home node is down or its disk is lost | Mirroring (3.x) or quorum queues |
| Consumer crashed before finishing work | Manual ack **after** processing |
| Work was applied twice after a redelivery | Idempotent handlers / ID deduplication |

Keep each boundary separate as you work through the scenarios below—these are
the exact trade-offs that surface in design reviews and post-mortems.
