---
title: A record that cannot be read
summary: Send records your consumer cannot deserialize to a dead-letter topic, with the error and where they came from, and keep the partition moving.
kind: code
stage: failure
minutes: 9
concepts: [poison-pill, serialization]
assumes: [The poll loop]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/deserializing_consumer.py
  - target/confluent_kafka-2.16.2/src/confluent_kafka/error.py
kafka:
  topics:
    - {name: orders, partitions: 1, seed: {file: _orders.jsonl}}
    - {name: orders-dlt, partitions: 1}
  groups: [payments]
runtime:
  timeout: 60
  restarts: 2
  restart_delay_s: 1
hints:
  - "Three of the 50 records are not JSON. What does `DeserializingConsumer.poll()` do when it meets one, and what does the exception carry?"
  - "`ValueDeserializationError` has a `kafka_message` attribute: the raw record, with its key, value, topic, partition and offset."
checks:
  - id: parked
    type: records
    title: The three unreadable records are in `orders-dlt`, each with an `error` header
    topic: orders-dlt
    count: 3
    unique: key
    headers: [error]
    pass: "`orders-dlt` holds the 3 unreadable records, each once, with an `error` header."
  - id: processed
    type: sink
    title: All 47 readable orders were processed, each once
    count: 47
    unique: order_id
  - id: moved-on
    type: group
    title: "`payments` committed to the end of `orders`"
    group: payments
    topic: orders
    committed: end
---

A partner's integration sends one order with a truncated JSON body. The payments
consumer crashes on it, Kubernetes restarts it, it reads the same record from
the same committed offset, and crashes again. Every order behind that one, on
that partition, waits. One bad record has stopped a partition: a **poison
pill**.

## Where deserialization fails

`DeserializingConsumer` runs your key and value deserializers inside `poll()`.
When one raises, `poll()` raises too, instead of returning the record:

```python
consumer = DeserializingConsumer(kafkalab.client_config(
    group_id=..., value_deserializer=lambda value, ctx: json.loads(value)))
msg = consumer.poll(0.5)   # raises ValueDeserializationError
```

The exception classes are in `confluent_kafka/error.py`.
`ValueDeserializationError` (and `KeyDeserializationError`) are `ConsumeError`s,
and the note on `ConsumeError` says what you need: "In the event of a
serialization error the original message contents may be retrieved from the
`kafka_message` attribute." `e.exception` is the original error, here the
`JSONDecodeError`.

The client's position has already moved past the record when `poll()` raises.
So what happens next depends on your code:

| Your code | Result |
|---|---|
| lets it crash | restart, same committed offset, same record, crash: the partition is stuck |
| catches it and carries on | the record is skipped; nothing records that it existed |
| parks it and commits past it | the partition moves on; the bad record waits in a topic for a person |

## A dead-letter topic

A **dead-letter topic** (DLT) is an ordinary topic for records you could not
process. Write the raw bytes there unchanged, with headers that say why and
from where, flush, and only then commit past the record:

```python
except ValueDeserializationError as e:
    bad = e.kafka_message
    dlt.produce(kafkalab.topic("orders-dlt"), key=bad.key(), value=bad.value(),
                headers=[("error", str(e.exception)), ("source", f"{bad.topic()}/{bad.partition()}/{bad.offset()}")])
    dlt.flush(10)
    consumer.commit(message=bad, asynchronous=False)
```

`commit(message=...)` commits the offset after that record. Someone can fix the
records and write them back to `orders`; the headers tell them where each came
from.

## Common traps

- **Retrying a deserialization error.** The bytes will not change; it fails
  forever.
- **Logging and continuing.** The partition moves, but the record is gone
  without a trace, and nobody reprocesses it.
- **Committing before the DLT write is acknowledged.** A crash in between loses
  the record for good.

## Try it

`orders` holds 50 records; three of them are not valid JSON. If your program
exits with an error, the lab starts it again, up to two more times. Make the
consumer park the unreadable records in `orders-dlt` with an `error` header,
process the other 47, and commit to the end of the partition.

### What to look for

Three `parked offset` lines (or whatever you print), 47 orders in the sink, and
three records in `orders-dlt` in the run's panel.
