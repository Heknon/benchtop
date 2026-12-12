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
      seed: {count: 60, key: "o-{i}", value: '{{"order_id": "o-{i}", "amount": {round(10 + i * 1.5, 2)}, "card": "{"expired" if i % 20 == 7 else "slow-issuer" if i % 10 == 3 else "valid"}"}}'}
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

The card issuer behind some of your orders has a bad minute: its calls time out
for a few seconds, then work again. Other orders fail for good, because the
card has expired. The payments consumer cannot tell the two apart from the
error, so it treats every failure the same. What it can control is when it
tries again, and whether the orders behind a failing one wait.

## Three ways to retry

| Approach | What happens |
|---|---|
| retry at once, in place | the attempts land in the same second; a brief outage becomes a permanent failure |
| sleep and retry, in place | the partition stops while you sleep; every order behind it waits |
| retry topic with a delay | the main topic keeps flowing; the record comes back later |

Kafka has no delayed delivery: a record is readable as soon as it is written.
Kafka Connect and Kafka Streams both offer a dead-letter topic
(`errors.deadletterqueue.topic.name` in a sink connector,
`errors.dead.letter.queue.topic.name` in Streams), but neither retries on a
schedule. You build the delay yourself, with headers and a consumer that
waits.

## Writing the retry

On failure, write the record to `orders-retry` with two headers, then commit
the original:

```python
producer.produce(RETRY, key=msg.key(), value=msg.value(), headers=[
    ("attempts", str(attempts + 1)), ("not-before", str(now_ms + DELAY_MS))])
producer.flush(10)
main.commit(message=msg, asynchronous=False)
```

When `attempts` reaches the cap, write it to `orders-dlt` instead, with the
error. The cap is what turns "retry forever" into "a person looks at it".

## Reading the retry topic without sleeping

A second consumer, in its own group, reads `orders-retry`. Every retry record
waits the same `DELAY_MS`, so the records in a partition come due in order: if
the head is not due, nothing behind it is either. So when the head is early,
rewind to it and stop fetching the partition until it is due:

```python
tp = TopicPartition(msg.topic(), msg.partition(), msg.offset())
retry.seek(tp)
retry.pause([tp])
paused_until[tp] = due   # resume([tp]) once now >= due
```

`pause` stops fetching without leaving the group, so the consumer keeps its
partition and the loop goes on polling the main consumer in between. One
retry topic per delay keeps that property; mixing delays in one topic does
not.

A retried record may be charged after a crash between the charge and the
commit, so the charge must be safe to repeat (an idempotent consumer, keyed by
`order_id`).

## Common traps

- **Sleeping in the poll loop.** Every record behind the failing one waits,
  and a long enough sleep also passes `max.poll.interval.ms`.
- **No cap.** A record that will never succeed circles through the retry topic
  forever.
- **Losing the attempt count.** Without the header, each retry starts again at
  attempt one.
- **Retrying deserialization errors.** They fail the same way every time; send
  them straight to the dead-letter topic.

## Try it

The starter retries four times in a row, straight away, so the six
`slow-issuer` orders end up in the dead-letter topic with the expired cards.
Send failures to `orders-retry` with `attempts` and `not-before` headers,
read it with a second consumer that waits `DELAY_MS` without blocking
`orders`, and park a record in `orders-dlt` after its fourth failed attempt.

### What to look for

Three `parked after 4 attempts` lines, all for expired cards, and 57 rows in
the sink, six of them with `attempts` above 1. Each row's `at_ms` says how
long after the program started that order was charged: the first-time orders
should all come before the 5 s mark, the retried ones after it.
