---
title: Late records and grace
summary: Count an order that arrives 25 seconds late, drop one that arrives far too late, and emit exactly one final count per minute.
kind: code
stage: failure
minutes: 10
concepts: [windowing, streams-time]
assumes: [Tumbling and hopping windows]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/TimeWindows.java
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/Suppressed.java
kafka:
  topics:
    - name: orders
      partitions: 1
      config: {retention.ms: -1}
      seed:
        - {count: 12, key: acme, value: {order_id: "o-a{i}"}, timestamp: "{1767225600000 + 5000 * i}"}
        - {count: 4, key: acme, value: {order_id: "o-b{i}"}, timestamp: "{1767225660000 + 5000 * i}"}
        - {count: 1, key: acme, value: {order_id: "o-late", note: "placed 00:00:50, arrived after 00:01:15"}, timestamp: "1767225650000"}
        - {count: 6, key: acme, value: {order_id: "o-c{i}"}, timestamp: "{1767225680000 + 5000 * i}"}
        - {count: 1, key: acme, value: {order_id: "o-too-late", note: "placed 00:00:20, arrived after 00:01:45"}, timestamp: "1767225620000"}
        - {count: 1, key: acme, value: {order_id: "o-next"}, timestamp: "1767226200000"}
    - {name: billed-minutes, partitions: 1, config: {retention.ms: -1}}
runtime: {language: java, timeout: 60}
hints:
  - Draw stream time as the records arrive. When does the window starting at 00:00 end, and when does Streams stop accepting records for it?
  - "`TimeWindows` has a factory that takes a grace period as well as a size."
  - A windowed count emits updates as they happen. Which operator holds them back until the window can no longer change?
checks:
  - id: first-minute
    type: records
    title: The minute from 00:00 is billed once, with the late order
    topic: billed-minutes
    where: {window_start: 1767225600000}
    count: 1
    fields: {count: 13}
    fail: "The minute from 00:00 is not on `billed-minutes` exactly once with 13 orders (12 on time, one 25 s late)."
    pass: "00:00 is billed once, with 13 orders: the late one counted, the far-too-late one not."
  - id: second-minute
    type: records
    title: The minute from 00:01 is billed once
    topic: billed-minutes
    where: {window_start: 1767225660000}
    count: 1
    fields: {count: 10}
    fail: "The minute from 00:01 is not on `billed-minutes` exactly once with 10 orders."
    pass: "00:01 is billed once, with 10 orders."
  - id: open-window
    type: records
    title: Nothing is billed for a minute that is still open
    topic: billed-minutes
    where: {window_start: 1767226200000}
    count: 0
    fail: "`billed-minutes` holds a count for 00:10, a window that has not closed: a later order could still change it."
    pass: "No count for the still-open minute at 00:10."
---

Billing generates one invoice line per tenant per minute and charges customers based on
that exact line. Your windowed count from earlier lessons breaks billing in two ways:

1. **Duplicate updates.** A `KTable` emits a new record every time a running count
   flushes, so billing receives multiple lines for the same minute (`count=4`,
   `count=9`, `count=12`) and double-charges.
2. **Out-of-order arrivals.** Mobile clients queue orders while offline and flush them
   seconds or minutes later. An order placed at `00:00:50` can arrive *after* an order
   from `00:01:15`. With no grace period, that late order is silently dropped.

To bill accurately, you need to wait a bounded **grace period** for stragglers, ignore
records that arrive absurdly late, and emit **one final record** only after the window
can no longer change.

## Stream time and grace periods

Kafka Streams does not use your server's wall clock to decide when a window ends.
Instead, each task tracks **stream time**: the maximum event timestamp seen so far on
its input partition. Any record whose timestamp is earlier than current stream time is
**out of order**.

Whether an out-of-order record is accepted or dropped depends on the window's **grace
period**:

```text
window [00:00, 00:01)        grace = 30s
|-----------------------|.................|
00:00                 00:01            00:01:30
                                          ^
                      stream time >= 00:01:30 -> CLOSED
```

- **Still open (`streamTime < windowEnd + grace`):** the late record is folded into
  the window's state store, updating its count.
- **Closed (`streamTime >= windowEnd + grace`):** the window is permanently closed;
  any further records for it are dropped and counted in the `dropped-records` metric.

Switch from `TimeWindows.ofSizeWithNoGrace(size)` to
`TimeWindows.ofSizeAndGrace(size, grace)` to keep each window open for `grace` past
its end.

## Emitting exactly once with `suppress`

Adding a grace period lets late records update the window, but the `KTable` still
emits intermediate counts every time the record cache flushes. To hold every update
until the window permanently closes, chain `.suppress(...)`:

```java
orders.groupByKey()
    .windowedBy(TimeWindows.ofSizeAndGrace(
        Duration.ofMinutes(1), Duration.ofSeconds(30)))
    .count()
    .suppress(Suppressed.untilWindowCloses(
        Suppressed.BufferConfig.unbounded()));
```

`Suppressed.untilWindowCloses(...)` buffers pending window results in memory (backed
by a changelog) and emits each window **exactly once**—at the moment stream time
crosses `windowEnd + grace`. Because the window can never accept another record after
that point, the emitted value is guaranteed final. (`BufferConfig.unbounded()` never
evicts early; production services with high key cardinality can also configure bounded
buffers that emit early or shut down if memory limits are exceeded.)

> [!IMPORTANT]
> Stream time only advances when new records arrive on a partition. If traffic stops
> completely, the last open window will *not* close or emit until a future record with
> a later timestamp arrives to push stream time past `windowEnd + grace`.

## Common traps

- **Adding grace without `suppress`.** Late orders are counted, but intermediate
  updates still escape to `billed-minutes`, so billing sees an early line and a
  corrected line for the same minute.
- **Adding `suppress` without grace.** Billing gets one line per minute, but every
  order that arrives even one second after the minute ends is dropped before the final
  emission.
- **Expecting the final window (`00:10`) to emit.** No later record ever arrives to
  push stream time past `00:11:30`, so the `00:10` window remains open in the buffer.

## Try it

`orders` has a single partition, so there is one unified stream time. Configure a
1-minute tumbling window with a 30-second grace period and suppress intermediate
updates so each closed minute is emitted once to `billed-minutes`.

### What to look for

Exactly two records on `billed-minutes`:
- `00:00` (`1767225600000`) with count **13** (12 on-time orders plus `o-late` placed
  at `00:00:50` arriving when stream time was `00:01:15`, inside the 30 s grace).
- `00:01` (`1767225660000`) with count **10**.

`o-too-late` (placed at `00:00:20`, arriving after stream time reached `00:01:45`) is
dropped. The final order at `00:10` advances stream time to close `00:01`, while its
own `00:10` window stays open and is not emitted.

