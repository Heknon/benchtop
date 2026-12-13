---
title: Retry topics with delay
summary: Move failed records to a retry topic that is read only after a delay, cap the attempts, and park what still fails in a dead-letter topic, without holding up the main topic.
kind: code
stage: failure
minutes: 12
concepts: [retry-dlt, idempotent-consumer]
assumes: [A record that cannot be read]
sources:
  - target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/SinkConnectorConfig.java#DLQ_TOPIC_NAME_CONFIG
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#ERRORS_DEAD_LETTER_QUEUE_TOPIC_NAME_CONFIG
kafka:
  topics:
    - name: orders
      partitions: 2
      seed: {count: 60, key: "o-{i}", value: {order_id: "o-{i}", amount: "{10 + i * 2}", card: '{"expired" if i % 20 == 7 else "slow-issuer" if i % 10 == 3 else "valid"}'}}
    - {name: orders-retry, partitions: 1}
    - {name: orders-dlt, partitions: 1}
  groups: [payments, payments-retry]
runtime:
  timeout: 60
hints:
  - "The slow issuer recovers 5 s after the program starts. Four attempts a few milliseconds apart all land inside that window."
  - "A retry record can carry its own schedule in headers: how many attempts so far, and the time before which it must not be tried."
  - "When the head of the retry partition is not due, `seek` back to it and `pause` the partition; `resume` it when the time comes. Keep polling the main consumer meanwhile."
checks:
  - id: recovered
    type: sink
    title: All 57 chargeable orders were charged, each once
    count: 57
    unique: order_id
    pass: All 57 chargeable orders were charged, including the 6 whose issuer was down at first.
  - id: parked
    type: records
    title: Only the 3 expired cards reached `orders-dlt`, after 4 attempts each
    topic: orders-dlt
    count: 3
    unique: key
    headers: [error]
    fields: {"header:attempts": "4", "card": "expired"}
    pass: "`orders-dlt` holds the 3 expired-card orders, each with `attempts: 4` and an `error` header."
  - id: not-blocked
    type: sink
    title: Orders that worked first time were all charged before the issuer recovered
    where: {attempts: 1, at_ms: {gt: 5000}}
    count: 0
    pass: Every first-time order was charged in the program's first 5 s; retries did not hold up `orders`.
  - id: main-done
    type: group
    title: "`payments` committed to the end of `orders`"
    group: payments
    topic: orders
    committed: end
---

A card issuer behind some of your orders suffers a five-second hiccup: its API
times out briefly, then recovers. Meanwhile, a few other orders fail
permanently because the customer's card has expired. Your `payments` consumer
only sees a `ChargeFailed` exception—it needs to retry after a delay so
transient outages recover, cap the attempts so expired cards eventually land in
a dead-letter topic, and never hold up healthy customers' orders in the
meantime.

## Three ways to handle retries

| Approach | What happens at runtime |
|---|---|
| Retry immediately in a tight loop | All 4 attempts fire within milliseconds; a 5-second outage looks permanent and sends recoverable orders to the DLT |
| `time.sleep()` between retries in place | The partition freezes while sleeping; every healthy order behind it waits, and long sleeps trip `max.poll.interval.ms` |
| Dedicated retry topic with delay | The main topic keeps flowing at full speed; failed records wait off to the side and return after a fixed delay |

Kafka has no built-in delayed delivery—once a record is appended to a topic, it
is immediately readable. You build delayed retries yourself by combining a
**retry topic**, **record headers**, and a consumer that **pauses** when the
next record is not due yet:

```text
orders (main) --[ok]---------> sink (charged immediately)
      |
   [fail]
      v
orders-retry (headers: attempts, not-before)
      |   seek + pause until now >= not-before
      +---[ok]---------------> sink
      +---[fail, < max]------> orders-retry (attempts + 1)
      +---[fail, == max]-----> orders-dlt (parked)
```

## Scheduling a retry with headers

When a charge fails on attempt `attempts`, check whether you have hit
`MAX_ATTEMPTS`. If not, produce the record to `orders-retry` with two headers—
the incremented attempt count and the earliest timestamp (`not-before`) when it
may be retried—flush, and commit the original record on the source consumer:

```python
producer.produce(
    RETRY,
    key=msg.key(),
    value=msg.value(),
    headers=[
        ("attempts", str(attempts + 1)),
        ("not-before", str(now_ms + DELAY_MS)),
    ],
)
producer.flush(10)
main.commit(message=msg, asynchronous=False)
```

When `attempts` reaches `MAX_ATTEMPTS`, produce to `orders-dlt` with `error`
and `attempts` headers instead. That cap prevents an unrecoverable record from
looping forever.

## Waiting without blocking the poll loop

A second consumer (in its own `payments-retry` group) reads `orders-retry`.
Because every record written to `orders-retry` carries the exact same fixed
`DELAY_MS`, records inside a retry partition arrive in **monotonic `not-before`
order**: if the head record is not due yet, nothing behind it is due either.

When the retry consumer polls a record whose `not-before` timestamp is still in
the future, do not `sleep()`. Instead, rewind the partition's fetch position to
that record, pause the partition, and record when to resume it:

```python
tp = TopicPartition(msg.topic(), msg.partition(), msg.offset())
retry.seek(tp)
retry.pause([tp])
paused_until[tp] = due_ms  # resume([tp]) once now_ms >= due_ms
```

Walk through why this works cleanly:

- `seek(tp)` moves the consumer's cursor back to the early record so it will be
  delivered again once the delay elapses.
- `pause([tp])` tells the client to stop fetching from that partition while
  keeping the consumer in its group and heartbeating normally.
- Meanwhile, your loop keeps polling `main` without interruption, and on each
  iteration checks `paused_until` to call `retry.resume([tp])` as soon as
  `now_ms >= due_ms`.

> [!NOTE]
> The monotonic-delay trick works because every record on `orders-retry` uses
> the same fixed `DELAY_MS`. If you need exponential backoff (for example,
> 10 s, 1 min, 10 min), create one retry topic per delay tier (`orders-retry-10s`,
> `orders-retry-1m`, `orders-retry-10m`) rather than mixing different delays in
> a single partition.

Because a crash between charging a card and committing the offset can replay a
retried record, the charge operation should be **idempotent** (keyed by
`order_id`).

## Common traps

- **Calling `time.sleep()` inside the poll loop.** Sleeping freezes the entire
  partition—blocking every healthy order behind the failing one—and risks
  exceeding `max.poll.interval.ms`.
- **Omitting an attempt cap.** A permanently failing record (like an expired
  card) will bounce through `orders-retry` forever, burning CPU and broker
  storage.
- **Dropping the `attempts` header on re-produce.** When a retry fails again,
  read its existing `attempts` header and increment it—resetting to `1` creates
  an infinite loop.
- **Sending deserialization errors to a retry topic.** Unparseable bytes will
  fail identically on every retry; route them directly to `orders-dlt`.

## Try it

`orders` holds 60 orders: 51 valid cards, 6 `slow-issuer` cards (whose issuer
recovers 5 seconds after your program starts), and 3 `expired` cards. The
starter retries 4 times in a tight loop, so all 6 `slow-issuer` orders fail
immediately and land in `orders-dlt`.

Update the starter so that:

1. Failed charges go to `orders-retry` with `attempts` and `not-before`
   headers, while `orders` continues processing healthy orders immediately.
2. A second consumer (`payments-retry`) reads `orders-retry`, using `seek()`
   and `pause()`/`resume()` to wait until `not-before` without sleeping or
   blocking `main`.
3. Records that still fail on attempt `MAX_ATTEMPTS` (4) are parked in
   `orders-dlt` with `error` and `attempts` headers.

### What to look for

All 51 healthy orders should be charged within the first 5 seconds (`at_ms <= 5000`),
all 6 `slow-issuer` orders should recover and appear in the sink with
`attempts > 1` (57 total orders in the sink), and only the 3 `expired` cards
should appear in `orders-dlt` with `attempts: 4` and an `error` header.
