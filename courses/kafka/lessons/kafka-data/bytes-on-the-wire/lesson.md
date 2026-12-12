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

A broker never looks inside a record. To Kafka, a key and a value are byte arrays,
and the cluster stores and returns exactly the bytes it was given. Whatever turns
your `dict` into those bytes decides who can read them: a Python-only format such as
`repr()` or `pickle` works until the first consumer written in Java, Go or SQL shows
up, and then every record on the topic is noise to it.

```text
 order --serializer--> bytes --> topic --> bytes
 (dict)                                       |
                                       deserializer
                                              |
                                  object (any language)
```

The **serializer** is the producer's half of that contract and the **deserializer**
the consumer's. They have to agree on a format, and nothing in Kafka checks that they
do: a mismatch shows up as a consumer that crashes, or worse, one that reads garbage.

`SerializingProducer` is the confluent-kafka producer with serializers built in. You
give it a `key.serializer` and a `value.serializer`, each a callable that takes the
object and a `SerializationContext` (which topic, key or value) and returns bytes.
`produce()` calls them before the record joins the local queue:

```python
from confluent_kafka import SerializingProducer
from confluent_kafka.serialization import StringSerializer

producer = SerializingProducer(kafkalab.client_config(
    key_serializer=StringSerializer("utf_8"),
    value_serializer=lambda order, ctx: json.dumps(order).encode(),
))
producer.produce(kafkalab.topic("orders"), key="o-1001", value=order)
```

`StringSerializer` encodes text with a codec, UTF-8 by default. The library also has
`IntegerSerializer` and `DoubleSerializer`, which write big-endian binary: 4 or 8
bytes that only a reader expecting exactly that can decode. Keys are usually ids, and
ids are best sent as text, because the key is also what other tools print, compare
and hash.

A failure inside a serializer raises `KeySerializationError` or
`ValueSerializationError` from `produce()` itself, before anything is sent. A broker
error arrives later, in the delivery report. When a send fails, that tells you which
side to look at.

## Common traps

- `str(order)` and `repr(order)` look like JSON in a terminal, but they use single
  quotes, `True` and `None`. `json.loads` rejects them.
- `repr()` of a string adds the quotes: the key becomes `'o-1001'`, which matches no
  other service's id.
- Turning every field into a string on the way out (`str(amount)`) makes the value
  valid JSON whose numbers are now text. Every consumer has to guess them back.

## Try it

The starter reads twenty orders from `orders.jsonl` and produces them with one
serializer for both key and value. Give the producer a key serializer that writes the
order id as UTF-8 text and a value serializer that writes the order as JSON.

### What to look for

Twenty records on `orders`. In the run's panel each key reads `o-10xx` with no
quotes, each value is a JSON object, and `amount_cents` is a plain number.
