---
title: Tumbling and hopping windows
summary: Count orders per tenant per minute with a tumbling window, and see what a hopping window would count instead.
kind: code
stage: happy
minutes: 9
concepts: [windowing]
assumes: [Counting and aggregating]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/TimeWindows.java
kafka:
  topics:
    - name: orders
      partitions: 3
      config: {retention.ms: -1}
      seed: {count: 40, key: "{['acme', 'globex'][i % 2]}", value: {order_id: "o-{i}"}, timestamp: "{1767225600000 + 4000 * i}"}
    - {name: orders-per-minute, partitions: 3, config: {retention.ms: -1}}
runtime: {language: java, timeout: 60}
hints:
  - "A windowed aggregation sits between `groupByKey()` and `count()`."
  - "The key after a windowed count is a `Windowed<String>`: it holds the tenant and the window, and the window has a `start()`."
  - Look at the `window_start` values on the output. How many distinct ones should 160 seconds of orders, starting on a minute, produce?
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
    fail: "Some results on `orders-per-minute` have a `window_start` that is not one of the three minutes the orders fall in."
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

The ops dashboard shows orders per tenant, and a total since the app started is
useless there: it only goes up. What it needs is a count per minute, so a tenant whose
orders stop shows a drop. That is a windowed aggregation: the same `count()`, per key
and per window of time.

## Which time

Each record carries a **timestamp**, set by the producer (or the broker) and kept in
the log. Streams assigns records to windows by that timestamp, not by the time the
app happens to process them. So reprocessing last week's orders gives last week's
per-minute counts, and the result does not depend on how fast the app runs. The
`orders` topic here holds 40 orders from 1 January 2026, 00:00:00 UTC
(1767225600000 ms), one every 4 seconds, alternating between `acme` and `globex`.

## Tumbling and hopping

`TimeWindows` defines fixed-size windows:

```java
.groupByKey()
.windowedBy(TimeWindows.ofSizeWithNoGrace(Duration.ofMinutes(1)))
.count()
```

- A **tumbling** window has a size and nothing else: one-minute windows that do not
  overlap, so each record is in exactly one. Windows are aligned to the epoch:
  `[00:00, 00:01)`, `[00:01, 00:02)`, and so on, whatever time the first record has.
- A **hopping** window also has an advance smaller than its size:
  `ofSizeWithNoGrace(Duration.ofMinutes(5)).advanceBy(Duration.ofMinutes(1))` is a
  five-minute window starting every minute. Each record is in five windows; each
  result is a moving five-minute count.
- "With no grace" means a record arriving after its window has ended is dropped. The
  lesson on late records is about that choice.

The result is a `KTable<Windowed<String>, Long>`. A `Windowed` key holds the original
key and the window; `window().start()` is the window's start in epoch milliseconds.
The output needs both, which is why `result(tenant, windowStart, count)` takes them.

## Common traps

- A hopping window where a per-minute count was asked for. Every record is counted in
  several windows, and the counts look too high.
- Dropping the window from the output key or value. Consumers then see a stream of
  counts per tenant with no idea which minute each belongs to.
- Expecting windows to start at the first record. They start at multiples of the
  window size since the epoch.

## Try it

Count orders per tenant per one-minute tumbling window, and pass each window's start
to `result`.

### What to look for

Results for three windows starting at 1767225600000, 1767225660000 and 1767225720000:
the orders span 160 seconds. Each tenant has 5 to 8 orders per minute.
