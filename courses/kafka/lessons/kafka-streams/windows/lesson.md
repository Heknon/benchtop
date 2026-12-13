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

An ops dashboard needs to alert when a tenant's order volume suddenly drops. A
lifetime running total (like the revenue aggregation from earlier) cannot show that—it
only ever climbs. To see rate and drop-offs, you need a **windowed aggregation**:
grouping records not just by key, but by *key and time bucket*.

## Event timestamps drive every window

Every Kafka record carries an epoch-millisecond timestamp stored right in the log.
Kafka Streams assigns each record to its time window using that **record timestamp**,
not the wall clock of the machine running your app. That means replaying last month's
orders through your topology produces last month's exact per-minute counts—completely
independent of how fast or slow your app processes them.

The `orders` topic here is seeded with 40 orders starting at `2026-01-01 00:00:00 UTC`
(`1767225600000` ms), spaced 4 seconds apart across two tenants.

## Tumbling vs hopping windows

`TimeWindows` defines fixed-size windows that you insert between `groupByKey()` and
`count()` (or `aggregate()`):

```java
orders.groupByKey()
    .windowedBy(TimeWindows.ofSizeWithNoGrace(Duration.ofMinutes(1)))
    .count();
```

Compare the two fixed-size shapes:

```text
Tumbling (1m):      |--00:00--|--00:01--|--00:02--|
                    (non-overlapping: 1 window per record)

Hopping (2m, 1m):   |-----00:00-----|
                              |-----00:01-----|
                    (overlapping: rolling count)
```

- **Tumbling windows** (`ofSizeWithNoGrace(size)`) are contiguous and non-overlapping.
  Every record falls into **exactly one** window. Boundaries always align to the Unix
  epoch (`[00:00, 00:01)`, `[00:01, 00:02)`, ...), never to the timestamp of the first
  record that arrives.
- **Hopping windows** add `.advanceBy(step)` where `step < size` (for example, a
  5-minute window advancing every 1 minute). Because consecutive windows overlap, each
  record is counted in `size / step` windows, producing a moving average or rolling
  count.
- **`WithNoGrace`** tells Streams to close a window the instant stream time reaches
  its end, dropping any late-arriving records. (You will add grace periods in a later
  lesson.)

## Working with `Windowed<K>` keys

A windowed aggregation returns a `KTable<Windowed<String>, Long>`. The key is no
longer a plain `String`—it wraps both:
- `windowedKey.key()` — the original tenant name,
- `windowedKey.window().start()` — the window's start time in epoch milliseconds
  (and `.end()` for its exclusive upper bound).

When converting back with `.toStream()`, preserve both the tenant and the window start
so downstream dashboards know *which* minute each count describes.

> [!NOTE]
> Window boundaries are always epoch-aligned multiples of the window size. A 1-minute
> window starting at `00:00:00` covers `[00:00:00.000, 00:01:00.000)` regardless of
> whether the first order arrived at `00:00:00` or `00:00:37`.

## Common traps

- **Using a hopping window when a per-minute bucket was requested.** Overlapping
  windows count each order multiple times, inflating totals and emitting extra window
  start times.
- **Dropping the window timestamp on output.** Writing just `tenant -> count` leaves
  downstream consumers unable to tell whether a record belongs to `00:00` or `00:01`.
- **Expecting windows to start at the first record's timestamp.** Fixed time windows
  always snap to epoch boundaries, not to incoming data.

## Try it

Update `App.java` to count orders per tenant in 1-minute tumbling windows, and pass
each window's `start()` timestamp into the `result(tenant, windowStart, count)`
helper.

### What to look for

Results on `orders-per-minute` should belong exclusively to the three one-minute
windows starting at `1767225600000` (`00:00`), `1767225660000` (`00:01`), and
`1767225720000` (`00:02`), since the 40 orders span 160 seconds. Each tenant has 5 to
8 orders per minute, and no count exceeds 8.

