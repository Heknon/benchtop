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
      seed: {count: 300, key: "o-{i}", value: '{{"order_id": "o-{i}"}}'}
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

The payments consumer commits every 200 records: committing after every record
costs a round trip each, and 200 is a good batch. It is correct when nothing
changes. Then the team scales from one pod to two, and for a few seconds after
each deploy some orders are charged twice.

## What a rebalance does to work in flight

When a member joins or leaves, the group **rebalances**: partitions are taken
from some members and given to others. The member that receives a partition
starts reading it at the group's **committed** offset. Anything the old owner
processed after its last commit is processed again.

```text
member A: processed o-0 .. o-149, last commit at offset 0
          |
          rebalance: p0 -> member B
          |
member B: starts p0 at committed offset 0 -> o-0 .. o-149 again
```

The client tells you before it takes partitions away. In the Java client this
is `ConsumerRebalanceListener.onPartitionsRevoked`; its doc string gives the
reason it exists: "By saving offsets in the onPartitionsRevoked(Collection)
call we can ensure that any time partition assignment changes the offset gets
saved." In confluent-kafka the callbacks are arguments of `subscribe()`:

```python
def on_revoke(consumer, partitions):
    consumer.commit(asynchronous=False)  # what this member has processed

consumer.subscribe([kafkalab.topic("orders")], on_assign=on_assign, on_revoke=on_revoke)
```

The callbacks run inside `poll()`, on your thread, between two records. So when
`on_revoke` runs, the record you last got from `poll()` has been processed, and
`commit()` with no arguments commits exactly up to it. Commit synchronously: the
partitions belong to someone else the moment the callback returns.

With the **eager** protocol (the `range` and `roundrobin` assignors), every
member gives up all its partitions at the start of each rebalance and gets a new
set at the end, even if it is the same set. The cooperative lesson shows the
alternative.

There is also `on_lost`: called when the partitions were already taken (the
member was evicted, as in the max.poll.interval.ms lesson). A commit there fails
because the member no longer owns them.

## Common traps

- **Committing only on a counter or a timer.** Correct between rebalances,
  wrong at every rebalance.
- **An asynchronous commit in `on_revoke`.** On this lab one still worked,
  because librdkafka happened to send it before rejoining. Nothing promises that,
  and an error in it goes unseen; a synchronous commit raises.
- **Slow work in the callback.** The whole group waits for every member's revoke
  to finish.

## Try it

Three seconds after your consumer starts, the lab starts a second member in
`payments`. It takes one partition for five seconds, processes nothing, and
leaves. Make the starter commit what it has processed when its partitions are
revoked, so that no order is processed twice.

### What to look for

The output shows `revoked`, then `assigned` with one partition, then both again
when the lab's member leaves. The sink holds 300 orders, each once.
