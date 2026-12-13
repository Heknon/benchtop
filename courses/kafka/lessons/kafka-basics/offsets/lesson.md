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

Suppose your payment processor crashed at `00:30 UTC`, and you need to rewind a
consumer to reprocess every payment it missed. To rewind safely, you cannot
guess from a dashboard — you need the exact offset per partition to hand to the
consumer. Guessing goes wrong in two classic ways: assuming every partition
starts at `0`, and treating the last record's offset as the end of the log.

Every partition has three key positions you can ask the broker for:

```text
payments p1: | deleted  | kept records ....... | next
offset:        0 ... 6    7  8  9  ...  19       20
                          ^                      ^
                   log start (low)        log end (high)
```

- **Log start offset (`earliest` / low watermark):** The first offset still
  stored on disk. When retention expires old segments — or when an admin
  deletes old records — log start moves forward. Offsets below it no longer
  exist. (Before your code runs, this lab trimmed the oldest records from two
  partitions of `payments`.)
- **Log end offset (`latest` / high watermark for readers):** The offset the
  *next* record will receive when appended, **not** the offset of the last
  existing record. If the last written record is at offset `19`, the log end is
  `20`.
- **Offset for a timestamp:** The first offset in that partition whose record
  timestamp is at or after a given time (in milliseconds since the Unix epoch).
  Each broker maintains a time index per log segment to answer this lookup
  quickly without scanning every record.

> [!TIP]
> Because log end is the *next* slot (exclusive), the math stays clean with no
> `+1` or `-1` adjustments: a partition holds `high - low` records, and a
> consumer group's lag is simply `high - committed`.

### Querying offsets from Python

On a `Consumer`, you can query all three positions directly (which is what
`starter.py` is set up to use):

```python
low, high = consumer.get_watermark_offsets(TopicPartition(TOPIC, p), timeout=10)
```

- `get_watermark_offsets()` returns a `(low, high)` tuple: `low` is the
  partition's log start offset, and `high` is the log end offset.

To look up offsets by timestamp, pass `TopicPartition` objects whose third
argument is the target timestamp in **milliseconds**:

```python
targets = [TopicPartition(TOPIC, p, LOOKUP_MS) for p in partitions]
results = consumer.offsets_for_times(targets, timeout=10)
```

- `offsets_for_times()` returns a list of `TopicPartition` objects with
  `.partition` and `.offset` filled in by the broker (or `-1` if no record in
  that partition has a timestamp at or after `LOOKUP_MS`).

You can also ask the exact same three questions through `AdminClient.list_offsets()`
with `OffsetSpec.earliest()`, `OffsetSpec.latest()`, and
`OffsetSpec.for_timestamp(ms)`, or from the shell with `kafka-get-offsets.sh`
(`--time -2`, `--time -1`, and `--time <ms>`).

## Common traps

- **Subtracting 1 from `high`.** Reporting `high - 1` gives the offset of the
  last record, not Kafka's log end. Any tool or lag calculation expecting the
  broker's log end will be off by one (and on an empty partition where
  `high == 0`, `high - 1` produces `-1`).
- **Assuming every partition starts at 0.** That is only true until retention
  or deletion trims old data. Seeking a consumer to offset `0` on a trimmed
  partition fails with an out-of-range offset and triggers
  `auto.offset.reset`.
- **Passing seconds instead of milliseconds.** Kafka timestamps are Unix epoch
  *milliseconds*. Passing Unix seconds (10 digits instead of 13) asks for a
  date in January 1970, which is before every record and returns the log start.

## Try it

The `payments` topic holds 60 records, timestamped one minute apart starting at
`2026-01-01 00:00 UTC`, spread evenly across 3 partitions (with two partitions
partially trimmed). `LOOKUP_MS` is set to `00:30 UTC`.

Fix the two `TODO` blocks in `starter.py` so the script prints one JSON line
with accurate `earliest`, `latest`, and `for_time` maps for all three
partitions.

### What to look for

Your JSON output should show three different `earliest` offsets (reflecting the
two trimmed partitions), the same `latest` offset on every partition, and
`for_time` offsets roughly halfway through each partition. Compare your output
with the partition start/end offsets shown in the run's panel.
