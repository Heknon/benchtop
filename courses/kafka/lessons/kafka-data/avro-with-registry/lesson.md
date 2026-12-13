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

Plain JSON solves the cross-language problem, but it creates two new ones.
First, every record repeats all of its field names (`"order_id"`, `"tenant"`,
`"amount_cents"`, `"placed_at"`) millions of times on the wire and on disk.
Second, JSON enforces no contract: if the checkout team renames `amount_cents`
or accidentally serializes it as `"1999"` instead of `1999`, the producer
writes happily and billing only discovers the break when its consumer crashes
in production.

A **Schema Registry** moves the contract into a shared service outside both
programs, and **Avro** replaces self-describing text with compact binary.
Instead of embedding the schema or field names in every record, the producer
registers its schema once under a **subject**, receives a numeric **schema
id**, and stamps a 5-byte header onto the front of every Avro payload:

```text
  byte 0     bytes 1-4            bytes 5..
 +------+--------------------+---------------------------+
 | 0x00 | schema id (int32)  | Avro binary payload       |
 +------+--------------------+---------------------------+
  magic  big-endian integer   packed values, no field names
```

Because Avro binary omits all field names and type tags, the bytes after byte 4
are just values packed back-to-back in schema order: a string, a string, an
int, a long. Without the schema, those bytes are unreadable. That is why the
5-byte header is mandatory: a consumer reads bytes 1-4, fetches that exact
schema from the registry once (then caches it in memory), and knows precisely
how to slice the remaining bytes. Later, when the schema changes, the registry
also checks whether the new version would break existing readers before
accepting it.

## Producing Avro through the registry

This lab runs Apicurio exposing the Confluent-compatible Schema Registry API,
so the standard `confluent-kafka` client talks to it directly via
`SCHEMA_REGISTRY_URL`:

```python
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroSerializer
from confluent_kafka.serialization import MessageField, SerializationContext

registry = SchemaRegistryClient({"url": os.environ["SCHEMA_REGISTRY_URL"]})
avro = AvroSerializer(registry, schema_text)
value = avro(order, SerializationContext(topic, MessageField.VALUE))
```

Here is what happens under the hood on each call:

1. `SchemaRegistryClient` configures the HTTP client that talks to the
   registry.
2. `AvroSerializer(registry, schema_text)` parses the Avro JSON schema from
   `order.avsc` and validates every dict against it before encoding.
3. On the first `avro(order, ctx)` call, the serializer computes the subject
   name from `ctx`, registers the schema (because `auto.register.schemas` is on
   by default), and caches the returned schema id locally.
4. On every subsequent call, it skips the network round trip, encodes `order`
   to Avro binary, and prepends `0x00` plus the 4-byte big-endian schema id.

The subject name comes from the **subject name strategy**. The default,
`TopicNameStrategy`, derives `<topic>-value` for values (`MessageField.VALUE`)
and `<topic>-key` for keys (`MessageField.KEY`) directly from the topic in
`SerializationContext`. In this lab, `kafkalab.topic("orders")` resolves to a
run-scoped topic (`run-<id>.orders`), so the registered subject is
`run-<id>.orders-value` (which the checks refer to as `orders-value`).

> [!TIP]
> Because `AvroSerializer` caches the schema id after the first record, it does
> not hit the Schema Registry on every `produce()` call. The registry is only
> on the hot path when a producer sees a new schema for the first time.

## Common traps

- **Passing the wrong topic name into `SerializationContext`**: passing
  `"orders"` instead of the actual topic variable `TOPIC` registers the schema
  under a different subject than the one consumers and tools expect for the
  topic you produced to.
- **Encoding bare Avro yourself (for example with `fastavro`)**: writing raw
  Avro bytes without the 5-byte registry header breaks every registry-aware
  consumer. The consumer interprets your first data byte as the magic byte
  `0x00` and fails immediately.
- **Type mismatches in the Python dict**: passing `"1999"` for an `int` field
  or omitting a required field raises `SerializationError` during
  serialization, before anything reaches Kafka — which is the contract working
  as intended.

## Try it

`order.avsc` defines the four-field `Order` schema. Build an `AvroSerializer`
from it in `starter.py` and use it to serialize each order's value while
keeping the keys as UTF-8 order IDs.

### What to look for

Twenty records on `orders` whose values are binary rather than plain JSON in
the run's panel, all starting with magic byte `0x00` and the same schema id,
plus one subject (`orders-value`) with version 1 in the registry.
