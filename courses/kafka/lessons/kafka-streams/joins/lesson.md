---
title: Joining streams and tables
summary: Enrich every order with its customer's tier by joining the order stream to a customers table, unknown customers included.
kind: code
stage: options
minutes: 10
concepts: [streams-joins]
assumes: [Counting and aggregating]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/JoinWindows.java
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/KTable.java
kafka:
  topics:
    - name: customers
      partitions: 3
      seed: {count: 10, key: "c-{i}", value: {customer_id: "c-{i}", tier: "{['gold', 'silver', 'bronze'][i % 3]}"}}
    - name: orders
      partitions: 3
      seed: {count: 30, key: "c-{i % 15}", value: {order_id: "o-{i}", customer_id: "c-{i % 15}", amount_cents: "{1000 + 50 * i}"}}
    - {name: enriched-orders, partitions: 3}
runtime: {language: java, timeout: 60}
hints:
  - "`customers` holds one current record per customer: read it as a table, not a stream."
  - Orders and customers share a key, so a stream-table join needs no re-keying. There are two such joins; compare what each does when the table has no row.
  - Count the orders on `enriched-orders` against the orders on `orders`.
checks:
  - id: every-order
    type: compare
    title: Every order reaches `enriched-orders` exactly once
    topic: orders
    field: order_id
    other: enriched-orders
    fail: "The orders on `enriched-orders` are not the 30 orders on `orders`, one each."
    pass: "All 30 orders reached `enriched-orders`, each once."
  - id: gold
    type: records
    title: Orders from gold customers carry `tier` gold
    topic: enriched-orders
    where: {customer_id: "~^c-[0369]$", tier: gold}
    count: 8
    fail: "The 8 orders from gold customers (c-0, c-3, c-6, c-9) do not all carry `tier` gold."
    pass: "The 8 orders from gold customers carry `tier` gold."
  - id: known
    type: records
    title: Every order from a known customer carries that customer's tier
    topic: enriched-orders
    where: {customer_id: "~^c-\\d$", tier: unknown}
    count: 0
    fail: "Some orders from customers c-0 to c-9 are marked `unknown`."
    pass: "No order from a known customer is marked `unknown`."
  - id: unknown
    type: records
    title: Orders from unknown customers carry `tier` unknown
    topic: enriched-orders
    where: {customer_id: "~^c-1[0-4]$", tier: unknown}
    count: 10
    fail: "The 10 orders from customers with no record (c-10 to c-14) are not all on `enriched-orders` with `tier` unknown."
    pass: "The 10 orders from unknown customers carry `tier` unknown."
---

Payments wants each order with the customer's tier, so gold customers skip the fraud
queue. Orders arrive on `orders`, keyed by customer id. Tiers live on `customers`,
also keyed by customer id, one record per customer, updated when a tier changes. For
each order you want the customer's tier at that moment. Not every order has a
customer record yet: new customers sign up and order in the same minute.

## Streams and tables

`builder.table(topic)` reads a topic as a **KTable**: for each key, only the latest
value counts, and Streams keeps it in a local store. `builder.stream(topic)` reads it
as a `KStream`, where every record is an event. Which one fits depends on what a
record means: a customer record replaces the last one; an order is a new fact.

A **stream-table join** looks up each stream record's key in the table at the moment
the record is processed:

```java
KTable<String, String> customers = builder.table(System.getenv("TOPIC_CUSTOMERS"), ...);
KStream<String, String> orders = builder.stream(System.getenv("TOPIC_ORDERS"), ...);
orders.join(customers, (order, customer) -> ...)       // inner
orders.leftJoin(customers, (order, customer) -> ...)   // left: customer may be null
```

- `join` emits a result only when the table has a row for the key; the other stream
  records are dropped, without an error or a log line.
- `leftJoin` emits a result for every stream record, with `null` for the table side
  when there is no row.
- Updates to the table do not emit anything by themselves. Only the stream side
  triggers output.

Both sides must be **co-partitioned**: keyed the same way, with the same number of
partitions, so customer `c-3` and its orders are processed by the same task. Here both
topics have three partitions and both are keyed by customer id. A `GlobalKTable`
(every instance holds the whole table) avoids that requirement at the cost of memory.

Stream-stream joins also exist, matching records from two streams within a time
window (`JoinWindows`); the order platform's `fulfilment` app joins `created` and
`paid` updates that way. They are for two kinds of event, not for looking up state.

## Common traps

- Reading `customers` as a stream. A stream-stream join then needs a window and
  matches only orders that happen near a tier change.
- `join` where every record must come out. Orders from new customers disappear and
  nothing reports it.
- Forgetting the `null` case in a `leftJoin`'s joiner; it throws on the first unknown
  customer and stops the stream thread.

## Try it

Join the orders to the customers table with the joiner `enrich(order, customer)`,
which writes `unknown` when `customer` is null, so that every order reaches
`enriched-orders`.

### What to look for

30 records on `enriched-orders`: 8 from gold customers, and 10 marked `unknown` from
the five customers (`c-10` to `c-14`) who have no record.
