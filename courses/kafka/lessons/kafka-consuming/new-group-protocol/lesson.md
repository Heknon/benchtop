---
title: The new consumer group protocol
summary: Run two consumers on the KIP-848 consumer group protocol, where the broker computes the assignment and members never stop all at once.
kind: code
stage: options
minutes: 7
concepts: [group-protocol]
assumes: [The poll loop]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#GROUP_PROTOCOL_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/internals/AsyncKafkaConsumer.java
kafka:
  topics:
    - name: orders
      partitions: 4
      seed: {count: 200, key: "o-{i}", value: '{{"order_id": "o-{i}"}}'}
  groups: [payments]
  watch: [payments]
runtime:
  timeout: 60
  instances: 2
  stagger_s: 3
hints:
  - "`describe_consumer_groups` reports each group's type. Which client setting chooses it?"
  - The new protocol has its own name for the setting's value; it is not `cooperative`.
checks:
  - id: protocol
    type: group
    title: "`payments` is a group of the `consumer` type"
    group: payments
    protocol: consumer
    pass: "`payments` runs on the consumer group protocol (KIP-848)."
  - id: split
    type: group
    title: The second member got a share of the partitions
    group: payments
    rebalances: ">=1"
  - id: processed
    type: sink
    title: Every order was processed, and none twice
    count: 200
    unique: order_id
  - id: clean
    type: exit
    title: Both copies exit cleanly
---

Every rebalance in the classic protocol is a barrier. All members rejoin, one
of them (the leader) runs the assignor on the client side, and the result is
handed back to everyone. A member that is slow to rejoin holds up the whole
group, and a client with a buggy assignor can break it. Since Kafka 4.0 there is
another way.

## The consumer group protocol (KIP-848)

With `group.protocol=consumer` the **broker** computes the assignment. Each
member sends a heartbeat with what it is subscribed to and what it owns; the
coordinator answers with the partitions it should own. Changes are applied one
member at a time and one partition at a time: a member gives up only the
partitions that move, and nobody waits for anybody else.

```text
classic:   join ... wait for all ... leader assigns ... sync
consumer:  heartbeat -> "you own 0,1"   heartbeat -> "drop 1"
                                         (others keep going)
```

The doc string of `group.protocol` in `ConsumerConfig.java`: "The supported
values are classic or consumer. The default value is classic." In librdkafka,
too, the default is still `classic`.

On the new protocol some settings move from the client to the broker:

| Classic (client side) | Consumer protocol |
|---|---|
| `partition.assignment.strategy` | `group.remote.assignor` on the client, or the broker's `group.consumer.assignors` |
| `session.timeout.ms`, `heartbeat.interval.ms` | the broker's `group.consumer.session.timeout.ms` and `group.consumer.heartbeat.interval.ms` |

`group.remote.assignor` "is applied only if group.protocol is set to consumer".
Your code stays the same: `subscribe()`, `poll()`, `commit()`, and the
`on_assign`/`on_revoke` callbacks, which now receive only the partitions that
change.

Kafka's Java client implements the new protocol in `AsyncKafkaConsumer`, a
rewrite of the consumer around a background thread. In Python you only change
the setting.

## Common traps

- **Leaving classic tuning in the config.** librdkafka refuses to create the
  consumer: "`session.timeout.ms` is not supported for `group.protocol=consumer`
  or share consumer. It is defined broker side". The same goes for
  `heartbeat.interval.ms` and `partition.assignment.strategy` ("Use
  `group.remote.assignor` instead").
- **Treating `on_assign` as the full assignment.** On this protocol it carries
  only the partitions added; on this lab a member that lost two partitions got
  `on_revoke` with those two and then `on_assign` with an empty list. Keep your
  own set if you need the whole picture.

## Try it

The lab starts your program twice, the second copy three seconds after the
first. Make both join `payments` on the consumer group protocol.

### What to look for

Each copy prints its assignment; the first gets all four partitions, then gives
up two when the second joins. The run's panel lists `payments` with type
`consumer`. The sink holds 200 orders.
