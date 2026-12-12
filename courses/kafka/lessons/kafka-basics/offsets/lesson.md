---
title: Offsets, log start and log end
summary: Look up each partition's log start, log end and the offset for a point in time.
kind: code
stage: options
minutes: 7
concepts: [offsets]
assumes: [Your first records]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/admin/OffsetSpec.java
  - target/kafka_2.13-4.3.2/bin/kafka-get-offsets.sh
kafka:
  topics:
    - name: payments
      partitions: 3
      config: {retention.ms: "-1"}
      seed: {count: 60, key: "pay-{i}", value: "payment {i}", partition: "{i % 3}", timestamp: "{1767225600000 + i * 60000}"}
  env: {LOOKUP_MS: "1767227400000"}
runtime:
  timeout: 30
hints:
  - Compare what you printed with the run's panel, which shows each partition's start and end offsets.
  - The log end is the offset the next record will get, not the offset of the last one. And a partition's first kept record need not be offset 0.
  - "`OffsetSpec` has one constructor per question: the start, the end, and a timestamp."
checks:
  - id: earliest
    type: report
    title: You printed each partition's log start
    fact: earliest
    topic: payments
    pass: "Your `earliest` matches the log start of all 3 partitions: 4, 7 and 0."
  - id: latest
    type: report
    title: You printed each partition's log end
    fact: latest
    topic: payments
    pass: "Your `latest` matches the log end of all 3 partitions: 20 each."
  - id: for-time
    type: report
    title: You printed each partition's offset for 00:30 UTC
    fact: for_time
    at: lookup
    topic: payments
    pass: "Your `for_time` matches the broker's answer for 2026-01-01 00:30 UTC: offset 10 on each partition."
  - id: clean
    type: exit
    title: The program exits cleanly
---

A payment service went down at 00:30 and you want to reprocess everything it
missed. You need a number to hand a consumer: "start partition 1 at offset N".
Guessing from a dashboard gets it wrong in two classic ways: assuming every
partition starts at 0, and treating the last record's offset as the end.

Each partition has three positions worth knowing:

```text
payments p1   deleted   | kept records ............ |
offset      0 ... 6     | 7  8  9 ... 19            | 20
                        ^ log start (earliest)       ^ log end (latest)
```

- The **log start offset** is the first record the partition still keeps.
  Retention, or an explicit delete, moves it forward; records below it are
  gone. On this topic, the lab deleted the oldest records of partitions 0
  and 1 before your program started.
- The **log end offset** (the **high watermark**, for readers) is the offset
  the *next* record will get. The last record is at log end minus 1, and a
  partition holds log end minus log start records.
- The **offset for a time** is the first offset whose record timestamp is at
  or after that time. The broker keeps a time index per segment for this.

The Admin API asks all three with `list_offsets` and an `OffsetSpec`:
`OffsetSpec.earliest()`, `OffsetSpec.latest()` and
`OffsetSpec.for_timestamp(ms)`, the same three questions `kafka-get-offsets.sh`
answers with `--time -2`, `--time -1` and `--time <ms>`.

```python
admin = AdminClient(kafkalab.client_config())
futures = admin.list_offsets({TopicPartition(TOPIC, 0): OffsetSpec.earliest()})
```

`list_offsets` returns one future per partition; `.result().offset` is the
answer. A consumer's `get_watermark_offsets()` returns the same start and end
as a pair, and `offsets_for_times()` the same lookup by time.

## Common traps

- **"Latest" as the last record.** Printing `high - 1` is off by one: Kafka's
  end offset is where the next write goes. Lag is end minus committed, with no
  correction.
- **Partitions start at 0.** Only until retention or a delete runs. A replay
  "from 0" on partition 1 here would fail: offsets 0 to 6 no longer exist, and
  the consumer falls back to `auto.offset.reset`.
- **Milliseconds.** Kafka timestamps are milliseconds since the epoch. A time in
  seconds is in 1970, before every record, and finds the log start.

## Try it

The topic `payments` holds 60 records, one per minute from 2026-01-01 00:00
UTC, spread over 3 partitions. `LOOKUP_MS` is 00:30 UTC. Print one JSON line
with three objects, `earliest`, `latest` and `for_time`, each mapping a
partition number to an offset.

### What to look for

Three different starts (the lab trimmed two partitions), the same end on every
partition, and lookup offsets about halfway along each one.
