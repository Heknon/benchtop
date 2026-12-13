---
title: Serializers and the bytes on the wire
summary: Turn order dicts into bytes that a consumer in any language can read back.
kind: code
stage: happy
minutes: 7
concepts: [serialization]
assumes: [Your first records]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/serialization/__init__.py
  - target/confluent_kafka-2.16.2/src/confluent_kafka/serializing_producer.py
kafka:
  topics:
    - {name: orders, partitions: 3}
runtime:
  timeout: 30
hints:
  - Look at what the run's panel shows for one record's key and value. Would a Java or Go consumer know what to do with those bytes?
  - "`confluent_kafka.serialization` ships ready-made serializers for strings, integers and doubles; a value serializer is any callable `(obj, ctx) -> bytes`."
  - Compare `repr("o-1001")` with the order id itself, and `repr(order)` with what `json.loads` accepts.
checks:
  - id: written
    type: records
    title: "`orders` holds the twenty orders"
    topic: orders
    count: 20
    pass: "`orders` holds the 20 orders."
  - id: keys
    type: records
    title: Every key is the order id as UTF-8 text
    topic: orders
    keyed: true
    format: utf8-key
    fields: {key: "~^o-\\d+$"}
    pass: All 20 keys are order ids written as UTF-8 text.
  - id: json
    type: records
    title: Every value is a JSON object
    topic: orders
    format: json
    pass: All 20 values decode as JSON objects.
  - id: numbers
    type: records
    title: Amounts are still numbers after the round trip
    topic: orders
    fields: {amount_cents: {gte: 1}}
    pass: "`amount_cents` is a number in all 20 values."
    fail: "`amount_cents` is not a JSON number in every value: a consumer would read text, or nothing, where an amount should be."
  - id: clean
    type: exit
    title: The program exits cleanly
---

A checkout service in Python writes orders to `orders`. Weeks later, the
warehouse team deploys a Go consumer on the same topic — and every single
message fails to parse. When you inspect the raw bytes on the broker, you see
`b"{'order_id': 'o-1001', 'paid': True}"`. Python's `repr()` looked fine in a
terminal, so nobody noticed it was never valid JSON.

Kafka itself will not catch this. A broker never parses or validates a record's
contents. To Kafka, a key and a value are opaque byte arrays: the cluster
stores the exact bytes a producer hands it and hands those exact bytes to every
consumer. Whatever turns your in-memory object into bytes decides which other
programs can ever read the topic.

```text
  order (dict)                      bytes on broker
       |                                   |
  [serializer] -----> bytes -----> [orders topic]
                                           |
                                    [deserializer]
                                           |
                                 object (Go, Java, SQL)
```

The **serializer** is the producer's half of the format contract; the
**deserializer** is the consumer's half. Both sides must agree on the wire
format out of band. When they disagree, Kafka happily delivers the bytes and
the consumer either crashes on decode or silently reads garbage.

## Wiring serializers into `SerializingProducer`

`SerializingProducer` wraps the confluent-kafka producer so you attach a
`key.serializer` and a `value.serializer` once at construction time. Each
serializer is a callable taking `(obj, ctx)` — the Python value and a
`SerializationContext` (carrying the topic name and whether this is a key or a
value) — and returning `bytes`. `produce()` invokes both before the record
enters the producer's local send buffer:

```python
from confluent_kafka import SerializingProducer
from confluent_kafka.serialization import StringSerializer

producer = SerializingProducer(kafkalab.client_config(
    key_serializer=StringSerializer("utf_8"),
    value_serializer=lambda order, ctx: json.dumps(order).encode("utf-8"),
))
producer.produce(kafkalab.topic("orders"), key="o-1001", value=order)
```

Walk through what happens on that `produce()` call:

1. `StringSerializer("utf_8")` turns `"o-1001"` into the 6 UTF-8 bytes
   `o-1001` — no surrounding quotes, no Python escaping.
2. The value serializer runs `json.dumps(order)` to produce standard JSON
   (double quotes, `true`/`null`, native numbers) and encodes it as UTF-8 bytes.
3. Only after both succeed does the record join the producer's local queue to
   be batched and sent to the broker.

The `confluent_kafka.serialization` module also ships `IntegerSerializer` and
`DoubleSerializer`, which write 4-byte or 8-byte big-endian binary numbers.
Those are compact, but only a consumer expecting that exact binary width can
decode them. For keys — which are almost always entity IDs — plain UTF-8 text
is usually the right choice: every language can read it, CLI tools print it
cleanly, and partition hashing stays easy to inspect and reproduce.

> [!NOTE]
> Serialization happens synchronously inside `produce()`, before any network
> I/O. A bad value raises `KeySerializationError` or `ValueSerializationError`
> right at the call site, whereas broker or network errors arrive later in the
> delivery callback. That split tells you immediately whether to debug your
> data or the cluster.

## Common traps

- **Using `str(order)` or `repr(order)` for JSON**: they look like JSON at a
  glance, but Python emits single quotes, `True`/`False`, and `None`. Any
  standard JSON parser in Go, Java, or Python (`json.loads`) rejects them at
  runtime.
- **Passing keys through `repr()`**: `repr("o-1001")` wraps the string in
  literal quote characters, putting `'o-1001'` on the wire instead of `o-1001`.
  Downstream joins and lookups against `"o-1001"` silently miss every key.
- **Stringifying numeric fields before encoding**: converting `amount_cents` to
  `"1999"` produces valid JSON, so nothing crashes on write, but every consumer
  now receives text where it expects a number and either fails type checks or
  falls back to brittle string parsing.

## Try it

The starter reads twenty orders from `orders.jsonl` and uses one `to_bytes`
function (backed by `repr()`) for both key and value. Replace it so the
producer writes each order ID as plain UTF-8 text for the key and each order
dict as valid JSON for the value.

### What to look for

Twenty records on `orders`. In the run's panel, each key reads `o-10xx` with no
extra quotes, each value decodes as a JSON object, and `amount_cents` is a
plain number rather than a quoted string.
