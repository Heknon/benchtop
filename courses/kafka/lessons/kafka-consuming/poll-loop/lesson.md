---
title: The poll loop
summary: Write a consumer loop that processes every record, handles errors, and closes so its offsets are committed and the group knows it left.
kind: code
stage: happy
minutes: 8
concepts: [consumer-groups, offset-commits]
assumes: [Your first records]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#GROUP_ID_CONFIG
kafka:
  topics:
    - name: orders
      partitions: 3
      seed: {count: 30, key: "o-{i}", value: {order_id: "o-{i}", amount: "{10 + i}"}}
  groups: [payments]
  during:
    - {at_s: 3, produce: {topic: orders, count: 10, key: "o-{30 + i}", value: {order_id: "o-{30 + i}", amount: "{40 + i}"}}}
runtime:
  timeout: 40
hints:
  - Look at what your loop does the first time `poll()` returns nothing. How long does joining a group take?
  - Compare the group's committed offsets with the end of each partition, and its member list after your program has exited.
checks:
  - id: processed
    type: sink
    title: Every order on `orders` was processed once
    count: 40
    unique: order_id
    pass: The consumer stored each of the 40 orders once.
  - id: committed
    type: group
    title: "`payments` committed offsets up to the end of every partition"
    group: payments
    topic: orders
    committed: end
  - id: left
    type: group
    title: The consumer left the group when it finished
    group: payments
    members: 0
    fail: "The program has exited, but `payments` still lists a member for it."
  - id: clean
    type: exit
    title: The program exits cleanly
---

A billing engineer writes their first Kafka consumer in twenty lines of Python:
connect, subscribe to `orders`, call `poll()`, and print the record. They run
it against a topic with thirty orders waiting, and it exits in one second
having printed nothing. They tweak it to loop until it drains the topic, run it
again, and it processes all thirty orders—then on the next run, it processes
the exact same thirty orders all over again.

Both surprises come from the same root cause: a Kafka consumer is not a simple
"fetch the next row" function. It is a stateful member of a **consumer group**
that has to negotiate partition ownership with a broker, track where it is in
each partition, and tell the cluster when it leaves.

## What `poll()` actually does

Creating a `Consumer(...)` and calling `subscribe()` do not contact the cluster
or assign any partitions. They only record your intent. The real work begins
when you enter the **poll loop** and call `poll(timeout)`.

On the first calls to `poll()`, the client discovers the group's **coordinator**
(one of the brokers), sends a join request, waits for the group to assign
partitions, and only then starts fetching records. While that handshake is in
flight, `poll()` waits up to its timeout and returns `None`.

```text
subscribe()    join + assign         fetching records
    |----------------|-------------------------------->
  poll() -> None   poll() -> None   poll() -> msg, msg
```

On a brand-new group, the broker normally waits `group.initial.rebalance.delay.ms`
(3 seconds by default) so other instances starting at the same time can join
together before the first assignment happens. That is why an empty `poll()`
right after `subscribe()` is completely normal—it means "no record arrived
within this timeout," not "the topic is empty."

Every call to `poll(timeout)` returns one of three things:

- `None`: the timeout elapsed with no record delivered. Loop and poll again.
- A `Message` with `msg.error()` set: a client or broker event rather than a
  data record (for example, an unknown topic or an authorization failure). It
  has no order payload to parse.
- A `Message` with `msg.error()` equal to `None`: a real record, carrying
  `key()`, `value()`, `partition()`, and `offset()`.

## Group membership and committed offsets

The `group.id` setting ties instances together into a consumer group. Kafka
divides the topic's partitions among the group's members and stores one
**committed offset** per partition on the broker: the offset of the *next*
record the group should read after a restart.

By default (`enable.auto.commit=True`), the client commits offsets in the
background every 5 seconds (`auto.commit.interval.ms`). If your process exits
before that timer fires—and without closing cleanly—those final offsets never
reach the broker, so the next run re-reads records you already handled.

## Closing is part of the loop

Always wrap the poll loop in a `try ... finally` block that calls
`consumer.close()`:

```python
consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("payments"),
    auto_offset_reset="earliest",
))
consumer.subscribe([kafkalab.topic("orders")])

try:
    while running:
        msg = consumer.poll(1.0)
        if msg is None:
            continue
        if msg.error():
            raise KafkaException(msg.error())
        handle(msg)
finally:
    consumer.close()
```

Walk through what each piece does:

- `auto_offset_reset="earliest"` tells a brand-new group (one with no committed
  offsets yet) to start from the beginning of each partition rather than waiting
  only for future records.
- `poll(1.0)` drives group coordination, sends heartbeats, and fetches records,
  waiting at most one second before returning `None` so your loop can check its
  stop condition.
- `if msg.error(): raise KafkaException(msg.error())` stops the loop from
  trying to decode an error event as JSON.
- `consumer.close()` does two critical things a crashed or unclosed process
  cannot: it flushes a final offset commit, and it sends a leave-group request
  to the coordinator so another member can take over its partitions right away.

> [!IMPORTANT]
> Without `consumer.close()`, the broker assumes the consumer might still be
> alive until `session.timeout.ms` (45 seconds by default) passes with no
> heartbeat. During that entire window, the abandoned consumer stays listed as
> a member and its partitions sit unread.

## Common traps

- **Breaking out of the loop on the first `None`.** Joining a group and
  receiving an initial partition assignment takes time, and producers write in
  bursts. Breaking on `None` exits before the consumer ever fetches a single
  record, or right between bursts. Stop on a time budget or a window of
  inactivity instead.
- **Decoding `msg.value()` before checking `msg.error()`.** Error messages
  returned by `poll()` carry an error object rather than a record payload.
  Passing `msg.value()` straight to `json.loads()` either crashes with a
  misleading decode error or silently corrupts downstream state.
- **Omitting `try ... finally: consumer.close()`.** Even if you call `close()`
  at the bottom of the script, an uncaught exception skips it. You lose the
  final offset commit and leave a ghost member in the group until the session
  timeout expires.

## Try it

`orders` starts with 30 orders spread across three partitions, and checkout
produces 10 more orders about three seconds after your program starts.

Update the starter's poll loop so that it:

1. Keeps polling when `poll()` returns `None` instead of exiting early.
2. Checks `msg.error()` on every message and raises `KafkaException` if an
   error is present.
3. Processes every order and records it with `kafkalab.sink()`.
4. Calls `consumer.close()` in a `finally` block so the final offsets are
   committed and the consumer leaves the group cleanly.

### What to look for

Your run should process all 40 orders (the initial 30 plus the 10 that arrive
mid-run). In the run panel, the `payments` group should show committed offsets
matching the end of every partition, and `0` active members once the program
exits.
