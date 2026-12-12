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
      seed: {count: 30, key: "o-{i}", value: '{{"order_id": "o-{i}", "amount": {10 + i}}}'}
  groups: [payments]
  during:
    - {at_s: 3, produce: {topic: orders, count: 10, key: "o-{30 + i}", value: '{{"order_id": "o-{30 + i}", "amount": {40 + i}}}'}}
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

The first consumer most people write polls once, sees nothing, and stops. Or it
reads everything, prints it, exits, and the next run of the same program reads
everything again. Both come from the same thing: a consumer is not a function
you call to get records. It is a member of a **consumer group**, with a
background thread, a position in each partition, and a membership the broker
tracks.

## What `poll()` really does

`Consumer(...)` and `subscribe()` return at once. Nothing has been assigned yet:
the client first finds the group's coordinator (a broker), joins the group and
waits for the assignment of partitions. Only then does it fetch. Until that has
happened, `poll()` waits for its timeout and returns `None`. On this lab the
first record arrived about 0.2 seconds after `subscribe()`, because the brokers
set `group.initial.rebalance.delay.ms` to 0. The broker default is 3000: on most
clusters a new group's first polls come back empty for about three seconds.

```text
subscribe()        join group        assigned        records
    |----------------|------------------|-------------->
  poll() -> None   poll() -> None    poll() -> msg, msg, ...
```

`poll()` returns one of three things:

- `None`: nothing arrived within the timeout. Normal; poll again.
- a `Message` whose `error()` is set: an event or a failure (an authorization
  error, an unknown topic). It has no record in it.
- a `Message` with a record: `key()`, `value()`, `partition()`, `offset()`.

The `group.id` names the group. Its members share the topic's partitions, and
the group stores one **committed offset** per partition: the offset of the next
record the group will read. With the defaults, the client commits every 5
seconds in the background (`enable.auto.commit`), whatever you did with the
records.

## Closing is part of the loop

`close()` does two things a crashed or abandoned consumer cannot: it commits
the offsets of what it has returned, and it tells the coordinator it is
leaving. Without it, the broker keeps the member in the group until
`session.timeout.ms` (45 seconds) has passed without a heartbeat, and its
partitions sit unread for that long.

```python
consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("payments"), auto_offset_reset="earliest"))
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

`auto_offset_reset="earliest"` makes a new group start at the beginning of
the topic; the lesson on where a group starts explains why it matters.

## Common traps

- **Stopping on the first `None`.** Right after `subscribe()` the group has not
  been assigned anything, so the first polls are empty. Stop on a time budget
  or on a period of silence, not on one empty poll.
- **Reading `value()` without checking `error()`.** An error message has no
  record; `value()` is `None` or an error string and the loop crashes or stores
  junk.
- **No `close()`.** The last offsets are never committed and the member hangs
  around in the group for 45 seconds.

## Try it

`orders` holds 30 orders on three partitions, and checkout writes 10 more about
three seconds after your program starts. Fix the starter's loop so it
keeps polling until nothing has arrived for a few seconds, checks for errors,
stores each order with `kafkalab.sink()`, and closes the consumer at the end,
even when something raised.

### What to look for

The run processes 40 orders. In the run's panel, the group `payments` has
committed offsets equal to the end of each partition, and no members once the
program has exited.
