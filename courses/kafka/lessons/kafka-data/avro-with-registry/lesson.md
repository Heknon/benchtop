---
title: Avro with Schema Registry
summary: Produce orders as Avro, with the schema kept in the registry and its id in every record.
kind: code
stage: happy
minutes: 10
concepts: [schema-registry, serialization]
assumes: [Serializers and the bytes on the wire]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/schema_registry/avro.py
  - target/confluent_kafka-2.16.2/src/confluent_kafka/schema_registry/schema_registry_client.py
kafka:
  registry: true
  topics:
    - {name: orders, partitions: 3}
runtime:
  timeout: 40
hints:
  - "`AvroSerializer` takes the registry client and the schema text; it is called like the serializers in the last lesson, with a `SerializationContext`."
  - The subject the serializer registers is derived from the topic name in the context you pass. Which topic name does your program actually write to?
  - Look at the first five bytes of a record in the run's panel. A registry-framed value starts with a zero byte.
checks:
  - id: written
    type: records
    title: "`orders` holds the twenty orders"
    topic: orders
    count: 20
    pass: "`orders` holds the 20 orders."
  - id: subject
    type: schema
    title: "The registry holds the schema under `orders-value`"
    topic: orders
    versions: 1
    fields: [order_id, tenant, amount_cents, placed_at]
    pass: "`orders-value` has version 1 with all four fields."
  - id: framed
    type: records
    title: Every value is framed with a schema id the registry knows
    topic: orders
    format: registry
    pass: All 20 values start with magic byte 0 and a schema id the registry knows.
  - id: clean
    type: exit
    title: The program exits cleanly
---

JSON carries its field names in every record and no types at all. Two teams that
share `orders` find out about each other's assumptions in production: one side
renames `amount_cents`, or starts sending it as a string, and the other side breaks
on the first record. Nothing stopped the change, because nothing knew what the
contract was.

A **schema registry** keeps the contract outside both programs. The producer registers
its schema once, under a **subject**, and the registry gives it a numeric **schema
id**. Every record then carries that id instead of the schema:

```text
 byte 0      bytes 1-4          bytes 5..
 +------+-------------------+---------------------------+
 | 0x00 | schema id (int32) | Avro binary of the order  |
 +------+-------------------+---------------------------+
  magic   big-endian          no field names, no types
```

**Avro** binary is compact because the schema says what comes in what order: a
string, a string, an int, a long. A consumer looks up the id in the registry (once,
then from its cache) and decodes with exactly the schema the record was written with.
The registry also refuses a new version of a subject that would break the subject's
readers; the next lesson but one is about that rule.

This lab's registry is Apicurio, through its Confluent-compatible API, which the
confluent-kafka registry client speaks. Your run gets `SCHEMA_REGISTRY_URL`:

```python
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroSerializer
from confluent_kafka.serialization import MessageField, SerializationContext

registry = SchemaRegistryClient({"url": os.environ["SCHEMA_REGISTRY_URL"]})
avro = AvroSerializer(registry, schema_text)
value = avro(order, SerializationContext(topic, MessageField.VALUE))
```

The first call registers the schema (`auto.register.schemas` is on by default) and
caches the id; later calls only encode. The subject comes from the **subject name
strategy**. The default, `TopicNameStrategy`, names it `<topic>-value` for values and
`<topic>-key` for keys, from the topic in the `SerializationContext`. In this lab the
topic is `run-<id>.orders`, so the subject is `run-<id>.orders-value`, and the checks
call it `orders-value`.

## Common traps

- Passing a different topic name in the context than the one you produce to
  registers the schema under a subject nobody looks at.
- Encoding Avro yourself (with `fastavro`, say) and producing the bare bytes skips
  the 5-byte header: a registry-aware consumer then reads the first byte of your data
  as the magic byte and fails.
- A dict whose types do not match the schema (`"1999"` for an `int`) raises
  `SerializationError` from the serializer call, before anything reaches Kafka.

## Try it

`order.avsc` holds the order schema. Build an `AvroSerializer` from it and use it for
the values; keep the keys as UTF-8 order ids.

### What to look for

Twenty records whose values are no longer readable text in the run's panel, all
naming the same schema id, and one subject with one version in the registry.
