---
title: Evolving a schema safely
summary: Add a field to the order schema without the registry refusing it or a consumer breaking.
kind: code
stage: failure
minutes: 10
concepts: [schema-evolution]
assumes: [Avro with Schema Registry]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/schema_registry/schema_registry_client.py
kafka:
  registry: true
  topics:
    - name: orders
      partitions: 3
      seed: {file: _orders.jsonl, format: registry, schema: order_v1.avsc}
  groups: [billing]
runtime:
  timeout: 45
hints:
  - Read the registry's answer in the output. Which check did version 2 fail, and against what?
  - Under BACKWARD, a reader with the new schema must be able to read every record written with the old one. What would it put in `currency` for those?
  - Billing still reads with version 1. Run your change in your head from billing's side, too.
checks:
  - id: version2
    type: schema
    title: "`orders-value` has a version 2 with `currency`"
    topic: orders
    versions: 2
    fields: [currency]
    pass: "`orders-value` has 2 versions; the latest has `currency`."
  - id: written
    type: records
    title: Checkout wrote its ten new orders
    topic: orders
    count: 20
    format: registry
    pass: "`orders` holds the 10 old and 10 new orders, all registry-framed."
  - id: billing
    type: sink
    title: Billing, still on version 1, read all twenty orders
    count: 20
    unique: order_id
    pass: Billing read all 20 orders with its version 1 schema.
  - id: clean
    type: exit
    title: The program exits cleanly
---

Checkout wants to record the currency of each order. The obvious change is one more
field in the schema, and the deploy fails on its first record:

```text
checkout could not write with the new schema: Schema being registered is
incompatible with an earlier schema for subject "run-<id>.orders-value", details:
... list of diff types: [currency at /fields/4] (HTTP status code 409, SR code 409)
```

The registry is doing its job. Each subject has a **compatibility** level, and before
it accepts a new version it checks the version against the existing ones. This lab's
global level is `BACKWARD`, the registry default:

| Level | A new version must... | So who upgrades first |
|---|---|---|
| `BACKWARD` | be able to read data written with the previous version | consumers |
| `FORWARD` | be readable by the previous version | producers |
| `FULL` | both | either |
| `NONE` | nothing | you coordinate it yourself |

The `_TRANSITIVE` variants check against every earlier version, not only the last.

Read `BACKWARD` from the reader's side. A consumer that has moved to version 2 will
still meet old records, ten of them on `orders` right now. Avro resolves each record
from the schema it was written with into the reader's schema, field by field by name:

```text
 written with v1           read with v2
 order_id    "o-3001"  ->  order_id    "o-3001"
 tenant      "globex"  ->  tenant      "globex"
 amount      1999      ->  amount      1999
 placed_at   ...       ->  placed_at   ...
 (nothing)             ->  currency    ?    <- where from?
```

A field the writer did not have can only be filled from the reader schema's
`default`. Without one, the record cannot be read, and that is the incompatibility
the registry reported. With `"default": "EUR"` every old order reads as euros.

The other direction matters too. Billing has not deployed yet and still decodes with
version 1 as its reader schema. A field version 1 does not know is simply skipped.
A field version 1 expects and version 2 removed, on the other hand, can only come from
version 1's own default. `BACKWARD` allows removing a field, because new readers do
not need it, and it says nothing about old readers. That is why, under `BACKWARD`,
consumers deploy before producers.

The registry client exposes the same check before you deploy:
`SchemaRegistryClient.test_compatibility(subject, schema)` asks whether a schema would
be accepted, and `get_compatibility(subject)` reads the level.

## Common traps

- Adding a field without a default. The registry refuses it under `BACKWARD`.
- Setting the subject's compatibility to `NONE` to get a change through. The next
  consumer to meet an old record finds out instead of the registry.
- Removing or renaming a field that consumers still read. The registry accepts the
  removal under `BACKWARD`, and every reader still on the old version fails on the
  new records.

## Try it

The starter's version 2 of the order adds `currency`. Change the schema so the
registry accepts it and billing, still reading with `order_v1.avsc`, reads all twenty
orders. Leave the billing half of the program as it is.

### What to look for

Checkout writes ten orders, billing reads twenty with no errors, and the registry
shows two versions of `orders-value`.
