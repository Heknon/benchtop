---
title: Event time on the record
summary: Give backfilled readings the time they were taken as their record timestamp, so lookups by time find them.
kind: code
stage: options
minutes: 7
concepts: [headers-timestamps]
assumes: [Headers for metadata]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#MESSAGE_TIMESTAMP_TYPE_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/admin/OffsetSpec.java
kafka:
  topics:
    - {name: readings, partitions: 1, config: {retention.ms: "-1"}}
  env: {LOOKUP_MS: "1767227400000"}
runtime:
  timeout: 45
hints:
  - Compare a record's timestamp in the run's panel with its `ts`. Which one did the lookup use?
  - "`produce()` takes a `timestamp=` argument. What unit does Kafka use for timestamps?"
  - The readings are one a minute from 00:00, so the first one at or after 00:30 is the 31st.
checks:
  - id: stored
    type: records
    title: "All 60 readings are on `readings`"
    topic: readings
    count: 60
    format: json
    pass: "`readings` holds the 60 readings."
  - id: event-time
    type: records
    title: Each record's timestamp is its reading's time
    topic: readings
    timestamp_from: ts
    pass: "All 60 record timestamps equal their reading's `ts`, from 00:00 to 00:59 on 2026-01-01."
    hint: Kafka timestamps are milliseconds since the epoch, like `ts`.
  - id: lookup
    type: output
    title: The lookup by time finds 00:30
    json: {for_time: {"0": 30}}
    pass: "offsets_for_times for 00:30 returned offset 30, the reading taken at 00:30."
    hint: offsets_for_times returns the first offset whose record timestamp is at or after the time you ask for.
---

A job backfills yesterday's meter readings, one a minute from midnight UTC.
An analyst asks for everything from 00:30 on and gets every record: the
lookup by time says the data starts at offset 0. Each reading has its time in
the value (`ts`), but the record's own timestamp says when the job ran.

Every record has a timestamp in milliseconds. With the topic's default
`message.timestamp.type=CreateTime`, it is whatever the producer set, and
librdkafka sets the time of `produce()` when you do not pass one. The
timestamp is what Kafka itself uses for time:

- `offsets_for_times` (and `OffsetSpec.forTimestamp`) finds the first offset
  whose timestamp is at or after a given time;
- time-based retention deletes segments by their newest timestamp;
- stream processors use it as event time for windows and joins.

Pass the event's time when you produce:

```python
producer.produce(TOPIC, key=r["meter"], value=json.dumps(r), timestamp=r["ts"])
```

With `message.timestamp.type=LogAppendTime` the broker overwrites it with the
time it stored the record; use that only when "when Kafka got it" is what
you want.

## Common traps

- **Seconds instead of milliseconds.** `ts // 1000` gives timestamps in
  January 1970; lookups and retention go wrong without an error.
- **Timestamps too far from now.** Brokers can refuse records whose
  timestamp is outside `message.timestamp.before.max.ms` and
  `message.timestamp.after.max.ms` of the broker's clock.
- **Event time in the value only.** Kafka cannot see inside the value; only
  the record timestamp counts for lookups and retention.

## Try it

Make every record carry its reading's `ts` as its timestamp. The program's
lookup for 00:30 should then return offset 30.

### What to look for

The printed `for_time` offset, and the record timestamps in the run's panel
next to `ts`.
