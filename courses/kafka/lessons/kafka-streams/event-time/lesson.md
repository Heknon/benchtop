---
title: Event time and timestamp extractors
summary: Window orders by when they were placed, read from the payload, not by when they reached Kafka.
kind: code
stage: options
minutes: 8
concepts: [streams-time]
assumes: [Tumbling and hopping windows]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#DEFAULT_TIMESTAMP_EXTRACTOR_CLASS_CONFIG
kafka:
  topics:
    - name: orders
      partitions: 3
      seed:
        - {count: 40, key: "{['acme', 'globex'][i % 2]}", value: {order_id: "o-{i}", placed_at: "{1767225600000 + 4000 * i}"}}
        - {count: 2, key: acme, value: {order_id: "o-legacy-{i}", note: "imported without a placed_at"}}
    - {name: orders-per-minute, partitions: 3, config: {retention.ms: -1}}
runtime: {language: java, timeout: 60}
hints:
  - Every order here reached Kafka in the last minute. Where does the time the order was placed live?
  - "A `TimestampExtractor` gets the consumed record; its value is the JSON string. `Consumed.with(...)` can take one."
  - Two records have no `placed_at`. What should a timestamp be for a record that cannot be placed in any window?
checks:
  - id: acme-first
    type: records
    title: "acme has 8 orders in the minute from 00:00"
    topic: orders-per-minute
    where: {tenant: acme, window_start: 1767225600000, count: 8}
    fail: "No record says acme had 8 orders in the window starting at 1767225600000 (00:00:00)."
    pass: "acme: 8 orders in the minute from 00:00:00."
  - id: globex-second
    type: records
    title: "globex has 8 orders in the minute from 00:01"
    topic: orders-per-minute
    where: {tenant: globex, window_start: 1767225660000, count: 8}
    fail: "No record says globex had 8 orders in the window starting at 1767225660000 (00:01:00)."
    pass: "globex: 8 orders in the minute from 00:01:00."
  - id: acme-third
    type: records
    title: "acme has 5 orders in the minute from 00:02"
    topic: orders-per-minute
    where: {tenant: acme, window_start: 1767225720000, count: 5}
    fail: "No record says acme had 5 orders in the window starting at 1767225720000 (00:02:00)."
    pass: "acme: 5 orders in the minute from 00:02:00."
  - id: only-minutes
    type: records
    title: Every result belongs to one of the three one-minute windows
    topic: orders-per-minute
    where: {window_start: "~^(?!1767225(600|660|720)000$)"}
    count: 0
    fail: "Some results on `orders-per-minute` are for a minute in which no order was placed."
    pass: "Every result is for 00:00, 00:01 or 00:02."
  - id: within-window
    type: records
    title: No count exceeds what one minute holds
    topic: orders-per-minute
    where: {count: {gt: 8}}
    count: 0
    fail: "Some counts on `orders-per-minute` are higher than any one minute holds: they span more than one minute."
    pass: "No count spans more than a minute."
---

The orders on `orders` were placed on 1 January 2026 between 00:00 and 00:02:40 UTC,
during an outage of the order service. They reached Kafka today, when a backfill job
replayed them. The per-minute count from the previous lesson puts all 42 into the
current minute, and the dashboard shows a spike today and nothing on the 1st.

## Three times

A record can carry several notions of time:

- **event time**: when the thing happened. Here, `placed_at` in the order's JSON.
- **ingestion time**: when the broker appended the record (`LogAppendTime` topics), or
  the producer's clock when it created the record (`CreateTime`, the default). The
  backfill job produced these records today, so their record timestamps are today.
- **processing time**: when the Streams app processes the record.

Windows, joins and grace periods in Streams use the timestamp a
**`TimestampExtractor`** returns for each record. The default,
`FailOnInvalidTimestamp`, returns the record's own timestamp (`default.timestamp.extractor`
in `StreamsConfig`). When event time lives in the payload, you write an extractor:

```java
public static class PlacedAt implements TimestampExtractor {
    public long extract(ConsumerRecord<Object, Object> record, long partitionTime) {
        // read placed_at from (String) record.value()
    }
}
builder.stream(topic, Consumed.with(Serdes.String(), Serdes.String()).withTimestampExtractor(new PlacedAt()))
```

`partitionTime` is the highest timestamp extracted so far on that partition, a
common fallback. A **negative** return value tells Streams the record has no valid
time: it drops the record, counts it in the `dropped-records` metric and logs a
warning. The default extractor throws on negative timestamps instead, which stops the
app; `LogAndSkipOnInvalidTimestamp` logs and skips.

The extracted time is also the timestamp of the records the app writes, so the
counts on `orders-per-minute` carry 2026-01-01 timestamps, not today's.

## Common traps

- Falling back to `record.timestamp()` for a record without `placed_at`. It lands in
  today's window, next to the January data, and nothing flags it.
- Returning `placed_at` in seconds when Streams expects milliseconds. Every order then
  lands in January 1970.
- Setting the extractor with `default.timestamp.extractor` as a class name in a
  single-file program. Streams then loads it by name; passing an instance with
  `Consumed` avoids the class loading question.

## Try it

Complete `PlacedAt` so it returns `placed_at`, or -1 when the value has none, and use
it for `orders`.

### What to look for

The same counts as in the previous lesson, in the windows starting at 1767225600000,
1767225660000 and 1767225720000, and nothing for today. The two orders without
`placed_at` are dropped; Streams logs a warning for each.
