---
title: Two groups, one log
summary: Two services read the same topic in full, each through its own consumer group.
kind: code
stage: happy
minutes: 7
concepts: [log-model, consumer-groups]
assumes: [Your first records]
sources:
  - target/kafka-4.3.2-src/storage/src/main/java/org/apache/kafka/storage/internals/log/UnifiedLog.java
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#GROUP_ID_CONFIG
kafka:
  topics:
    - name: orders
      partitions: 3
      seed: {count: 30, key: "order-{i}", value: "order-{i}"}
  groups: [billing, shipping]
runtime:
  timeout: 40
hints:
  - Look at the line each service prints at the end. How many records did the second one read, and why would it have nothing left?
  - A consumer group's position is stored per `group.id`. What position does the second service start from when it uses the first one's group?
checks:
  - id: billing
    type: output
    title: billing printed each of the 30 orders once
    lines: 30
    line_regex: "^billing order-\\d+$"
    unique_lines: "^billing (order-\\d+)$"
    pass: billing printed all 30 orders, each once.
  - id: shipping
    type: output
    title: shipping printed each of the 30 orders once
    lines: 30
    line_regex: "^shipping order-\\d+$"
    unique_lines: "^shipping (order-\\d+)$"
    pass: shipping printed all 30 orders, each once.
  - id: billing-committed
    type: group
    title: "`billing` committed the log end of every partition"
    group: billing
    committed: end
    pass: "`billing` committed the log end on all 3 partitions of `orders`."
  - id: shipping-committed
    type: group
    title: "`shipping` committed the log end of every partition"
    group: shipping
    committed: end
    pass: "`shipping` committed the log end on all 3 partitions of `orders`, on its own."
  - id: still-there
    type: records
    title: "`orders` still holds all 30 records after both read it"
    topic: orders
    count: 30
    pass: "`orders` still holds all 30 records: reading removed nothing."
---

Two services need every order: billing charges it and shipping packs it. If you
have used a work queue, the obvious design is one consumer per service on the
same queue. On a queue, a message one consumer takes is gone for the others,
so the two services would split the orders between them.

Kafka does not remove a record when it is read. A topic is a log on disk, and
records leave it only through retention (by age or size), never because
someone consumed them. The broker's `UnifiedLog` tracks a **log start offset**
(the first record still kept) and a **log end offset** (where the next record
will go); reading moves neither.

What moves is the reader's position. A **consumer group** is a set of consumers
that share the work of reading a topic, named by `group.id`. The group stores
its position per partition as a **committed offset**: the offset of the next
record it will read. Each `group.id` has its own committed offsets, so two
groups never see each other's progress.

```text
orders p0  [0][1][2][3][4][5][6][7][8][9]   log end 10
                               ^billing committed 7
                   ^shipping committed 4
```

Inside one group, the partitions are divided between the members, so each
record goes to one member: that is how a service scales out. Across groups,
every group reads everything. The rule of thumb: one group per service that
needs the data, as many members in it as you need for throughput.

```python
billing = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("billing"), auto_offset_reset="earliest"))
```

`auto_offset_reset="earliest"` matters for a brand-new group: with no committed
offset yet, it decides where to start, and the default (`latest`) would skip
the 30 orders already on the topic.

## Common traps

- **Sharing a `group.id` between services.** The second service joins as
  another member of the first one's group. Run one after the other, it starts
  at the offsets the first committed and reads nothing; run side by side, the
  two split the partitions and each sees about half the orders.
- **Thinking the data was consumed away.** If a service reads nothing, the
  records are still on the topic. Check the group's committed offsets, not the
  topic's contents.
- **Forgetting where a new group starts.** A second group that joins with the
  default `auto.offset.reset=latest` also reads nothing, for a different
  reason: it starts at the end.

## Try it

The starter runs billing, then shipping, against the 30 orders the lab put on
`orders` (3 partitions). Make shipping read every order too, and commit its
position.

### What to look for

Each service ends with a line saying how many records it read, and both counts
are the same. The run's panel shows two groups on `orders`, each with its own
committed offsets on the 3 partitions, and the topic's log start still at 0.
