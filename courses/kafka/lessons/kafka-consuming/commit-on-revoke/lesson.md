---
title: Committing on revoke
summary: Commit the records you have processed when a rebalance takes your partitions away, so nobody processes them again.
kind: code
stage: failure
minutes: 10
concepts: [rebalancing, offset-commits]
assumes: [Commit after processing]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerRebalanceListener.java
  - target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi
kafka:
  topics:
    - name: orders
      partitions: 2
      seed: {count: 300, key: "o-{i}", value: {order_id: "o-{i}"}}
  groups: [payments]
  watch: [payments]
  during:
    - {at_s: 3, join: {group: payments, hold_s: 5, assignor: range}}
runtime:
  timeout: 60
hints:
  - "Print what happens in `on_revoke` and `on_assign`, and count how many records you processed since the last commit when the revoke came."
  - The member that gets a partition starts from the group's committed offset. Compare that offset with the last record you processed.
checks:
  - id: rebalanced
    type: group
    title: The group rebalanced while your consumer ran
    group: payments
    rebalances: ">=1"
    fail: "The lab saw no change in `payments`' assignment, so the rebalance this lesson is about never reached your consumer."
  - id: no-duplicates
    type: sink
    title: No order was processed twice across the rebalance
    count: 300
    unique: order_id
    pass: Each of the 300 orders was processed exactly once, across the rebalance.
  - id: committed
    type: group
    title: "`payments` finished with its offsets at the end of `orders`"
    group: payments
    topic: orders
    committed: end
---

To avoid paying a broker round trip on every single record, the payments
consumer commits offsets in batches of 200. During steady traffic it works
flawlessly. Then the team scales from one pod to two during a busy afternoon—and
for a few seconds after every deploy or autoscale event, dozens of orders get
charged twice.

## What a rebalance does to uncommitted work

When a new member joins a consumer group (or an existing one leaves), Kafka
**rebalances** partitions across the group. Whoever receives a partition begins
reading from the group's last **committed offset** on the broker—not from where
the previous owner's in-memory loop happened to be.

Any record the old owner already processed since its last commit is invisible
to the new owner, so the new owner reads and processes it all over again:

```text
member A: processed o-0..o-149 (last commit: offset 0)
          |
          rebalance: partition 0 moves to member B
          |
member B: starts p0 at committed offset 0 -> replays o-0..149
```

## Saving your progress in `on_revoke`

Before the client hands a partition back to the group, it gives your code one
last chance to flush state and save offsets via a **rebalance callback**. In
`confluent-kafka`, you pass `on_assign` and `on_revoke` to `subscribe()`:

```python
def on_revoke(consumer, partitions):
    consumer.commit(asynchronous=False)

consumer.subscribe(
    [kafkalab.topic("orders")],
    on_assign=on_assign,
    on_revoke=on_revoke,
)
```

Walk through why this works cleanly:

- **Runs on your poll thread.** `on_revoke` is invoked *inside* `poll()`,
  between two records. When it runs, your loop has already finished processing
  the last record returned by `poll()`, so calling `commit()` with no arguments
  saves the exact offset of everything you completed.
- **Must be synchronous.** Use `asynchronous=False` so the broker confirms the
  commit *before* `on_revoke` returns. The moment the callback returns, the
  consumer relinquishes ownership and another member can start reading those
  partitions.
- **Reset your batch counter if you track one.** If your loop counts records
  since the last commit, reset that counter after committing in `on_revoke` so
  your book-keeping stays accurate.

With the **eager** protocol (`range` and `roundrobin` assignors), every member
revokes *all* of its partitions at the start of a rebalance and receives a fresh
assignment at the end—even for partitions it ends up keeping. The next lesson
explores cooperative rebalancing, which revokes only the partitions that
actually move.

> [!NOTE]
> There is also an `on_lost` callback for exceptional cases where partitions
> were *already* taken away (for example, after exceeding
> `max.poll.interval.ms`). Inside `on_lost`, committing will fail because this
> member no longer owns the partitions.

## Common traps

- **Committing only on a counter or a timer.** A batch counter of 200 is fine
  while membership is static, but any rebalance that lands at record 149 replays
  all 149 records on the new owner.
- **Using an asynchronous commit inside `on_revoke`.** An async commit returns
  immediately without waiting for the broker. If it arrives late—after the new
  owner has already started reading or committed—you either get duplicate
  processing or a silent failure.
- **Doing slow work inside `on_revoke`.** Under an eager rebalance, the entire
  group is paused waiting for every member's revoke callback to finish. Keep it
  fast: flush and commit, nothing more.

## Try it

`orders` holds 300 orders across two partitions. Three seconds after your
consumer starts, a second member joins `payments`, takes one partition for five
seconds (without processing anything), and then leaves.

Update the starter so that `on_revoke` commits the work processed since the
last batch commit before partitions are handed off, ensuring no order is
processed twice across the rebalance.

### What to look for

Your output should print `revoked` followed by `assigned` with one partition
when the second member joins, and both callbacks again when it leaves. The sink
should hold all 300 unique orders with zero duplicates, and `payments` should
finish with committed offsets at the end of both partitions.
