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

Billing exports one line per tenant per minute, and charges what the line says. The
windowed count from the earlier lessons has two problems for that. It writes an
update every time a count changes, so billing sees several lines for one minute.
And orders arrive out of order: the mobile app queues orders while a phone is offline
and sends them seconds or minutes later. An order placed at 00:00:50 that arrives
after one from 00:01:15 belongs to the first minute, and that minute's line was
already written.

## Stream time and grace

Streams has no wall clock for windows. It tracks **stream time**: the highest
timestamp seen so far on a partition. A record whose timestamp is below stream time
is **out of order**. Whether it still counts depends on the window's **grace period**:

```text
window [00:00, 00:01)                 grace 30 s
|---------------------------|.................|
                          00:01            00:01:30   <- stream time past here:
                                                         the window is closed
```

- A record for a window that has ended but whose end plus grace is still ahead of
  stream time is added: the window is still open.
- Once stream time passes window end plus grace, the window is closed. Later records
  for it are dropped and counted in the `dropped-records` metric.

`TimeWindows.ofSizeWithNoGrace(size)` closes each window at its end.
`TimeWindows.ofSizeAndGrace(size, grace)` keeps it open for `grace` more.

## One final result

`suppress` holds a KTable's updates back:

```java
.count()
.suppress(Suppressed.untilWindowCloses(Suppressed.BufferConfig.unbounded()))
```

`untilWindowCloses` emits each window's result once, when stream time passes its end
plus grace, and never again. The buffer keeps the pending results in memory (and in a
changelog); `unbounded()` never drops them, and other buffer configs bound the memory
and either emit early or stop the app when full.

Stream time moves only when records arrive. A window closes only when a record with a
later timestamp arrives on that partition; at the end of a quiet day, the last window
waits for the first order of the next.

## Common traps

- Grace without `suppress`. Late records are counted, and every change still goes out,
  so billing sees an early count and a corrected one.
- `suppress` with no grace. One line per minute, and the line misses every late order.
- Expecting the last window to appear. Nothing closes it until a later record moves
  stream time on.

## Try it

`orders` has one partition, so one stream time. Accept orders up to 30 seconds late
and emit one final count per window to `billed-minutes`.

### What to look for

Two lines on `billed-minutes`: 13 orders for 00:00 (12 on time, plus the one placed at
00:00:50 that arrived after 00:01:15) and 10 for 00:01. The order placed at 00:00:20
arrives after stream time reached 00:01:45, beyond the grace period, and is dropped.
The order at 00:10 closes 00:01, and its own window stays open.
