---
title: Ordered processing
summary: Two consumers on one queue process messages out of order. Keep a standby without losing order.
kind: code
minutes: 7
sources:
- "key:x-single-active-consumer"
concepts: [single-active-consumer]
assumes: [Prefetch and fair dispatch]
runtime: {timeout: 40}
ledger: {latency_ms: 20, slow_ids: {upd-1: 800, upd-5: 800}}
checks:
- id: sac
  type: queue
  title: "`updates` is a single-active-consumer queue"
  where: {name: updates, arguments: {x-single-active-consumer: true}}
  hint: "Single active consumer is a queue argument only (no policy key): `arguments={'x-single-active-consumer': True}`."
- id: standby
  type: events
  title: Both consumers registered (one active, one standby)
  event: consumer.created
  where: {queue: updates}
  count: {min: 2}
  noun: consumers on `updates`
  hint: Keep both consumers; the second is your failover.
- id: ordered
  type: ledger
  title: Every account's updates were applied in sequence order
  applied: {count: 60}
  order_by_key: true
  hint: >-
    With two active consumers, each gets every other message. While one is
    stuck on a slow update, the other applies the next update for the same
    account.
hints:
- Ordering in a queue is only kept if one consumer processes it, one message at a time.
- "Declare the queue with `arguments={'x-single-active-consumer': True}`. The broker then delivers to one consumer and keeps the others idle until it goes away."
---

RabbitMQ queues are FIFO: messages are **delivered** in the order they were
enqueued. That does *not* mean they are **processed** in order.

The moment you attach a second consumer for high availability, RabbitMQ
dispatches messages across both workers. Suppose Consumer A receives update #1
for `acct-a` and hits a slow database query, while Consumer B receives update
#2 for the same account and finishes in 20 ms. Update #2 commits before update
#1, corrupting the account's state. Redeliveries can also break order: if a
consumer crashes and its unacked message is requeued, another consumer may
already have processed later updates.

## High availability without losing order

Running a single consumer process preserves order, but leaves you with zero
failover when that process crashes or deploys. **Single active consumer**
(SAC) resolves the tension: you run multiple consumers on the same queue, and
RabbitMQ delivers exclusively to **one** active consumer while holding the
others as idle standbys.

```text
                  ┌─▶ Consumer A (active: gets msgs)
updates (SAC) ────┤
                  └─  Consumer B (standby: idle until
                                  A disconnects)
```

If Consumer A disconnects or cancels, RabbitMQ immediately promotes Consumer B
to active—starting with any unacked messages that were returned to the queue.

Enable SAC with a queue argument at declaration time:

```python
channel.queue_declare(
    "updates",
    durable=True,
    arguments={"x-single-active-consumer": True},
)
```

> [!WARNING]
> `x-single-active-consumer` is a **queue argument only**—there is no policy
> key for it. Every client that declares the queue must pass the same
> argument, and adding it to an existing queue requires recreating the queue.

## Scaling beyond one worker

The trade-off with SAC is throughput: only one consumer processes a given
queue at a time. When you need both per-entity ordering *and* horizontal
scale, shard by entity key across `N` queues (for example, routing by
`hash(account_id) % N` or using a consistent-hash exchange) and enable SAC on
each shard. All updates for the same account stay strictly ordered in one
queue, while different accounts process in parallel across shards.

## Try it

The starter publishes 60 balance updates across three accounts (`acct-a`,
`acct-b`, `acct-c`), each with a sequence number, and launches **two**
consumer threads (`A` and `B`). Two of the updates (`upd-1` and `upd-5`) are
deliberately slow (800 ms), which causes the two active consumers to apply
updates out of order.

Keep both consumers running so you retain standby failover, and configure
`updates` so every account's updates are applied strictly in sequence order.
