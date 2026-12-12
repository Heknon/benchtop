---
title: Querying state from your service
summary: Answer "how many orders has this tenant placed?" straight from a Streams app's state store, without writing the counts to another database.
kind: code
stage: options
minutes: 9
concepts: [streams-scaling]
assumes: [Counting and aggregating]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#APPLICATION_SERVER_CONFIG
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/KTable.java
kafka:
  topics:
    - name: orders
      partitions: 3
      seed:
        count: 36
        key: "{['acme', 'acme', 'globex', 'initech', 'acme', 'globex'][i % 6]}"
        value: {order_id: "o-{i}", tenant: "{['acme', 'acme', 'globex', 'initech', 'acme', 'globex'][i % 6]}", amount_cents: "{1000 + 37 * i}"}
runtime: {language: java, timeout: 60}
hints:
  - "`KafkaStreams.store(...)` gives you a read-only view of a named store. When does it work, and what does it throw before then?"
  - The app needs to be RUNNING, and the store needs to have caught up with the topic, before the answers are final.
  - A key nobody has ordered for is simply absent from the store.
checks:
  - id: acme
    type: output
    title: "The app reports 18 orders for acme"
    regex: "orders for acme: 18\\b"
    fail: "The output has no line `orders for acme: 18`."
    pass: "acme: 18 orders, read from the store."
  - id: globex
    type: output
    title: "The app reports 12 orders for globex"
    regex: "orders for globex: 12\\b"
    fail: "The output has no line `orders for globex: 12`."
    pass: "globex: 12 orders."
  - id: initech
    type: output
    title: "The app reports 6 orders for initech"
    regex: "orders for initech: 6\\b"
    fail: "The output has no line `orders for initech: 6`."
    pass: "initech: 6 orders."
  - id: missing
    type: output
    title: "A tenant with no orders is reported as none, not as an error"
    regex: "orders for hooli: none"
    not_regex: "InvalidStateStoreException|Exception in thread"
    fail: "Either `orders for hooli: none` is missing or the query threw (see the output)."
    pass: "hooli: none, and no query threw."
---

Support asks "how many orders has globex placed?" a hundred times a day. The Streams app
already keeps exactly that count in a state store. Copying the counts into another
database to answer the question means a second system to run and keep in sync.

## Reading a store from the app

**Interactive queries** let the process that runs the topology read its own stores. Name
the store with `Materialized.as`, then ask `KafkaStreams` for a read-only view of it:

```java
ReadOnlyKeyValueStore<String, Long> store = app.store(
    StoreQueryParameters.fromNameAndType("orders-per-tenant", QueryableStoreTypes.keyValueStore()));
Long n = store.get("globex");   // null when globex has no orders
```

The view reads the local RocksDB store. It works only while the app is RUNNING and owns
the task: during startup or a rebalance, `store()` throws `InvalidStateStoreException`,
and a caller retries. A key that was never counted returns `null`.

## Several instances

Each instance holds only the stores of its own tasks: with three partitions over three
instances, each holds about a third of the tenants. To answer for any tenant, every
instance sets **`application.server`**, the host and port of its own query endpoint. The
group shares these, so any instance can find which one owns a key:

```java
p.put(StreamsConfig.APPLICATION_SERVER_CONFIG, "localhost:7070");
KeyQueryMetadata where = app.queryMetadataForKey("orders-per-tenant", "globex",
    Serdes.String().serializer());
// where.activeHost(): forward the request there if it is not this instance
```

Streams finds the owner but carries no requests between instances: the HTTP (or gRPC)
endpoint that forwards them is yours. This lab runs one instance, so every key is local.

## Common traps

- Querying right after `start()`. The app is still REBALANCING, and the first call
  throws `InvalidStateStoreException`.
- Treating `null` as an error. It means the store has no entry for that key.
- Answering from a store that has not caught up. Right after a restart the counts can
  be behind the topic; check lag or wait before trusting them.

## Try it

The starter counts orders per tenant into `orders-per-tenant` and prints placeholders.
Wait until the store can be queried and holds all 36 orders, then print the count for
each tenant in `TENANTS`, with `none` for a tenant that has no orders.

### What to look for

Four lines: acme 18, globex 12, initech 6 and hooli none, each with the partition of the
key and the host from `application.server`.
