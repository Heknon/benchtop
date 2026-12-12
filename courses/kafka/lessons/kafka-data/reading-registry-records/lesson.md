---
title: Reading registry-framed records
summary: A JSON consumer meets checkout's Avro orders. Make it decode every one of them.
kind: code
stage: failure
minutes: 7
concepts: [schema-registry]
assumes: [Avro with Schema Registry]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/schema_registry/avro.py
kafka:
  registry: true
  topics:
    - {name: orders, partitions: 3}
  groups: [billing]
runtime:
  timeout: 40
hints:
  - Print the first six bytes of one value with `msg.value()[:6]`. Which of them belong to the order?
  - The registry client package has a deserializer to match the serializer from the last lesson. What does it need to know, and what does it look up by itself?
  - Thirty records were written with two schema versions. Compare an order from the first twenty with one from the last ten.
checks:
  - id: all
    type: sink
    title: Every order on the topic was decoded and stored once
    count: 30
    unique: order_id
    pass: The sink holds all 30 orders, each once.
  - id: amounts
    type: sink
    title: Every stored amount is the amount checkout wrote
    where: {amount_cents: {gte: 500, lte: 25000}}
    count: 30
    pass: All 30 amounts are between 500 and 25000 cents, as written.
    fail: "Fewer than 30 stored orders have an `amount_cents` checkout could have written (500 to 25000 cents)."
  - id: currency
    type: sink
    title: Orders written with version 2 keep their currency
    where: {currency: "~^[A-Z]{3}$"}
    count: 10
    pass: The 10 orders written with version 2 carry their currency.
    fail: "Fewer than 10 stored orders carry a `currency`, and 10 were written with schema version 2."
  - id: clean
    type: exit
    title: The program exits cleanly
---

The billing team's consumer has read `orders` as JSON for a year. Then checkout moved
to Avro through the schema registry, and every record now fails:

```text
cannot decode partition 1 offset 0: 'utf-32-be' codec can't decode bytes in
position 4-7: code point not in range(0x110000)
```

Nothing is wrong with the records. They are framed the way the last lesson framed
them: a zero **magic byte**, a 4-byte big-endian schema id, then Avro binary that has
no field names in it. `json.loads` guesses the text encoding from the leading zero bytes (UTF-32, here),
and the bytes that follow are not text in any encoding.

```text
 00 | 00 00 00 05 | 0c 6f 2d 32 30 30 31 ...
 ^    ^             ^
 |    schema id 5   Avro: string length 6, "o-2001", ...
 magic byte
```

The consumer's half of the contract is `AvroDeserializer`. Given only the registry
client, it reads the id from each record, fetches that schema from the registry (once
per id, then from its cache) and decodes the record with it:

```python
from confluent_kafka.schema_registry.avro import AvroDeserializer

avro = AvroDeserializer(registry)
order = avro(msg.value(), SerializationContext(msg.topic(), MessageField.VALUE))
```

The schema a record was written with is the **writer schema**. You can also pass a
schema of your own, the **reader schema**: the deserializer then resolves each record
from its writer schema into yours, filling defaults for fields you have and the
writer did not, and dropping fields the writer had and you do not. Without a reader
schema you get every field the record was written with.

The registry id is what makes this work when a topic holds more than one version. A
consumer that strips five bytes and decodes the rest with a schema file it keeps
locally reads version 1 records correctly and misreads everything else: Avro binary
is a sequence of values in schema order, so a field added in the middle shifts every
value after it.

## Common traps

- Skipping the header and decoding with a local copy of the schema. It works on the
  first day and silently produces wrong values after the producer's next schema
  change.
- Passing a reader schema "to be safe" when you want everything the producer sent:
  fields your schema lacks are dropped without a warning.
- Catching the decode error and carrying on, as the starter does, turns a broken
  consumer into one that quietly loses records.

## Try it

`orders` holds 30 orders that checkout wrote through the registry. Change the
consumer so it decodes each value through the registry and stores the whole order
with `kafkalab.sink`.

### What to look for

No decode errors, 30 rows in the sink, and the last ten rows have a field the first
twenty do not.
