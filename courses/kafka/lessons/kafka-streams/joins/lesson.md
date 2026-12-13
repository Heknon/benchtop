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

The payments team wants every order enriched with its customer's loyalty tier so
`gold` customers can bypass the manual fraud queue. Orders arrive on `orders`, keyed
by `customer_id`. Customer profiles live on `customers`, also keyed by `customer_id`,
with a new record emitted whenever a customer's tier changes.

One real-world catch: new customers can sign up and place an order in the same minute,
so an order may arrive before any customer record exists for that ID. Those orders
must still flow through—never silently vanish.

## Stream-table joins: looking up current state

The two inputs represent different kinds of data:

- `orders` is a **`KStream`**: every record is an independent event.
- `customers` is a **`KTable`**: every record replaces the previous profile for that
  `customer_id`, maintained in a local state store.

A **stream-table join** treats each incoming order as a lookup against the table's
current row for the same key:

```text
orders (KStream, key=c-3)     customers (KTable, key=c-3)
  c-3 {order_id:o-3}    --->   lookup("c-3") -> {tier:gold}
                                      |
                                      v
                        enriched: c-3 {o-3, tier:gold}
```

```java
KTable<String, String> customers =
    builder.table(System.getenv("TOPIC_CUSTOMERS"),
        Consumed.with(Serdes.String(), Serdes.String()));
KStream<String, String> orders =
    builder.stream(System.getenv("TOPIC_ORDERS"),
        Consumed.with(Serdes.String(), Serdes.String()));

orders.join(customers, (order, customer) -> ...)      // inner join
orders.leftJoin(customers, (order, customer) -> ...)  // left join: customer may be null
```

Key semantics to keep straight:

- **`join` (inner join)** emits only when a matching key exists in the `KTable`. If
  the table has no row for that key, the order is silently dropped—no error, no log.
- **`leftJoin`** emits a record for *every* incoming stream event, passing `null` as
  the `customer` argument when no matching row exists in the table.
- **Only the stream side triggers output.** Updating a customer's tier in `customers`
  updates the local store for future orders; it does not re-emit past orders.

## Co-partitioning: why both topics must align

Each Streams task processes one partition of `orders` alongside the *same partition
number* of `customers`. For the lookup to happen locally without network hops, both
topics must be **co-partitioned**:

1. Same key (`customer_id`),
2. Same partition count (both have 3 partitions here),
3. Same partitioning strategy (murmur2 hash of the key).

If you need to enrich against a small reference table without co-partitioning, Kafka
Streams also offers `GlobalKTable`, which replicates the entire table onto every
instance at the cost of extra memory and disk. (For joining *two event streams* within
a time window—such as matching `created` and `paid` events—Kafka Streams provides
windowed stream-stream joins via `JoinWindows`.)

> [!WARNING]
> An inner `join` drops unmatched orders with zero errors and zero metrics by default.
> Whenever the reference table might lag behind or lack a key, reach for `leftJoin`
> and handle `null` explicitly in your joiner.

## Common traps

- **Reading `customers` as a `KStream` instead of a `KTable`.** A stream-stream join
  requires a time window (`JoinWindows`), so an order only matches a customer who
  updated their tier within that recent window.
- **Using inner `join` when every order must pass through.** Orders from brand-new
  customers (`c-10` through `c-14`) silently disappear.
- **Forgetting to guard against `null` in `leftJoin`.** Dereferencing `customer` when
  a key is missing throws a `NullPointerException` and kills the stream thread.

## Try it

Wire `orders` to `customers` using the starter's `enrich(order, customer)` helper
(which sets `tier` to `"unknown"` when `customer` is `null`) so that every order
reaches `enriched-orders`.

### What to look for

All 30 orders should appear on `enriched-orders`: 8 from `gold` customers (`c-0`,
`c-3`, `c-6`, `c-9`), every known customer (`c-0` to `c-9`) carrying their actual
tier, and 10 orders from unknown customers (`c-10` to `c-14`) marked `tier: unknown`.

