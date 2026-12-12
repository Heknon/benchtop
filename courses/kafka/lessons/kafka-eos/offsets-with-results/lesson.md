---
title: Storing offsets with the results
summary: Write each result together with the offset it came from, and resume from the stored offsets on assignment, so a crash can neither lose nor repeat a record.
kind: code
stage: options
minutes: 10
concepts: [idempotent-consumer, seek-replay]
assumes: [An idempotent sink]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/admin/OffsetSpec.java
kafka:
  topics:
    - name: orders
      partitions: 2
      seed: {count: 400, key: "c-{i % 25}", value: {order_id: "o-{i}", total: "{20 + i % 70}"}}
  groups: [billing]
runtime:
  timeout: 90
  crash: {after_s: 4}
hints:
  - "A result and a commit are two writes to two systems. Whatever order you put them in, a crash can fall between them."
  - "If the position is part of the row, where would you look for it when the partition is assigned to you again?"
  - "`on_assign` may change the offsets of the partitions it is given and pass them to `consumer.assign()`."
checks:
  - id: once
    type: sink
    title: Each of the 400 orders has exactly one row
    count: 400
    unique: order_id
    pass: 400 rows, one per order, across the crash.
  - id: complete
    type: compare
    title: Every order on the topic is in the sink
    topic: orders
    field: order_id
    sink: true
  - id: no-commits
    type: group
    title: The group committed no offsets
    group: billing
    exists: false
    pass: "`billing` has no committed offsets: the positions live only in the sink."
  - id: crashed
    type: sink
    title: The program was killed and stored rows on both starts
    attempts: 2
---

The billing consumer writes one invoice row per order and commits offsets every
50 records. An idempotent insert would hide the duplicates a crash causes, but
invoices have no natural key the business is willing to put a unique index on.
There is another way to make the replay harmless: never let the result and the
position disagree.

## Two writes, one crash

The group's committed offset lives in Kafka; the result lives in your
database. Two writes to two systems are not atomic:

| Order | Crash between them |
|---|---|
| result, then commit | the record is processed again: a duplicate |
| commit, then result | the record is never processed: a gap |

If the offset is a column of the result row, both are written in one database
transaction. After a crash the database holds exactly the results whose
positions it also holds.

## Seek on assignment

The group still assigns partitions, but the consumer ignores the group's
committed offsets and decides where to start itself:

```python
def on_assign(consumer, partitions):
    last = {}
    for row in kafkalab.sink_rows():
        last[row["partition"]] = max(last.get(row["partition"], -1), row["offset"])
    for tp in partitions:
        tp.offset = last[tp.partition] + 1 if tp.partition in last else OFFSET_BEGINNING
    consumer.assign(partitions)

consumer.subscribe([TOPIC], on_assign=on_assign)
```

The stored offset is the last record processed, so the next one to read is
that plus one. A partition with no rows starts at the beginning
(`OFFSET_BEGINNING`, what `OffsetSpec.earliest()` asks for in the admin API).
With `enable.auto.commit=false` and no `commit()` call, the group commits
nothing: `kafka-consumer-groups.sh --describe` shows no offsets for it, and
lag tools that read committed offsets cannot see this consumer's progress.
That is the price.

In a real database the lookup is a query, per partition:
`SELECT max(offset) FROM invoices WHERE topic = ? AND partition = ?`.

## Common traps

- **Resuming at the stored offset itself.** That record was processed
  already; it is read and stored again.
- **Writing the offset in a separate transaction.** Then it is two writes
  again, and you are back to the table above.
- **Keying the stored offset by partition only.** With more than one topic,
  partition 0 of one topic overwrites partition 0 of another.

## Try it

The starter writes rows without positions and commits to the group every 50
records; it is killed after 4 seconds. Store `topic`, `partition` and
`offset` in each row, start each assigned partition after its last stored
offset, and stop committing to the group.

### What to look for

After the restart, a line per partition with the offset it starts at, one
after the last row stored for it, and 400 rows in the sink.
