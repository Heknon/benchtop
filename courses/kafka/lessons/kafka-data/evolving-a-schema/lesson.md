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

Checkout now supports multiple currencies, so the team adds a `currency` field
to the `Order` schema and ships. On the very first order, the producer blows up
with HTTP 409:

```text
checkout could not write with the new schema: Schema being registered is
incompatible with an earlier schema for subject "run-<id>.orders-value", details:
... list of diff types: [currency at /fields/4] (HTTP status code 409, SR code 409)
```

Nothing is broken in the registry — it just prevented a production outage. In a
running Kafka system, producers and consumers do not upgrade in lockstep. Old
records sit in the topic for days, and old consumers keep running during a
rolling deploy. Each subject in Schema Registry has a **compatibility** level
that enforces which schema changes are safe while two versions coexist.

This lab uses the registry's default level, `BACKWARD`:

| Level | New version must... | Upgrade order |
|---|---|---|
| `BACKWARD` | read data written with the previous version | consumers first |
| `FORWARD` | be readable by the previous version | producers first |
| `FULL` | satisfy both `BACKWARD` and `FORWARD` | either order |
| `NONE` | satisfy no check at all | manual coordination |

The `_TRANSITIVE` variants (`BACKWARD_TRANSITIVE`, `FORWARD_TRANSITIVE`,
`FULL_TRANSITIVE`) run the same check against every earlier version in the
subject, not just the immediately preceding one.

## Why `BACKWARD` rejected `currency`

Think about what happens the moment a consumer upgrades to version 2 and reads
one of the ten old version 1 records already sitting on `orders`. Avro resolves
the record field by field from the **writer schema** (v1) into the **reader
schema** (v2):

```text
  written with v1           read with v2
  order_id    "o-3001"  ->  order_id    "o-3001"
  tenant      "globex"  ->  tenant      "globex"
  amount      1999      ->  amount      1999
  placed_at   ...       ->  placed_at   ...
  (absent)              ->  currency    ???  <-- no value!
```

The old record has no `currency` bytes on disk. Avro can only populate a field
the writer never wrote if the reader schema declares a **`default`** for it
(for example, `"default": "EUR"`). Without a default, a v2 reader cannot decode
v1 records, so the registry refuses version 2 under `BACKWARD`.

## The other half of a rolling deploy

Now look from billing's side. Billing has not upgraded yet and still passes
`order_v1.avsc` as its reader schema. When billing encounters a new v2 record:

- Any extra field in v2 that v1 does not mention (`currency`) is simply
  skipped. Billing decodes all four v1 fields without error.
- If v2 had *removed* a field that v1 still expected (and v1 had no default for
  it), billing would crash on the first v2 record. `BACKWARD` does not block
  field removal because it only checks *new reader on old data*, not *old
  reader on new data* — which is why under `BACKWARD`, consumers must upgrade
  before producers.

> [!TIP]
> You can check compatibility in CI before deploying using
> `SchemaRegistryClient.test_compatibility(subject, schema)` and inspect the
> active rule with `get_compatibility(subject)`.

## Common traps

- **Adding a required field with no default**: under `BACKWARD` (and `FULL`),
  the registry rejects it with HTTP 409 because upgraded consumers could not
  read historical records already in the topic.
- **Switching compatibility to `NONE` to unblock a deploy**: this silences the
  registry's guardrail and pushes the failure onto every consumer when it hits
  an incompatible record at runtime.
- **Removing or renaming a field while old consumers are still live**:
  `BACKWARD` allows removing a field because v2 readers do not need it, but v1
  consumers still expecting that field will fail as soon as v2 records arrive.

## Try it

In `starter.py`, `ORDER_V2` adds `currency` to the order schema, causing the
registry to reject it. Update `ORDER_V2` (do not change the registry's
compatibility setting or the billing consumer) so the registry accepts version
2, checkout writes its ten new orders, and billing — still reading with
`order_v1.avsc` — decodes all twenty orders.

### What to look for

Checkout writes 10 orders with version 2, billing reads all 20 orders (10 old +
10 new) with zero errors, and `orders-value` shows 2 versions in the registry.
