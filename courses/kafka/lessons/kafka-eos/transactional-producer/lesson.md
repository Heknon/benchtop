---
title: The transactional producer
summary: Write an order and its lines to two topics as one transaction, and abort the whole thing when a line fails, so readers see complete orders or nothing.
kind: code
stage: happy
minutes: 8
concepts: [transactions]
assumes: [The idempotent producer]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#TRANSACTIONAL_ID_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/TransactionManager.java
kafka:
  topics:
    - {name: carts, partitions: 1, seed: {file: _carts.jsonl}}
    - {name: orders, partitions: 2}
    - {name: order-items, partitions: 2}
  groups: [checkout]
runtime:
  timeout: 60
hints:
  - "The problem shows up only when a line fails after the order and earlier lines are already sent. What would let you take those back?"
  - "`init_transactions()` once, then per cart `begin_transaction()`, the produces, and either `commit_transaction()` or `abort_transaction()`."
checks:
  - id: orders
    type: records
    title: A read_committed reader sees exactly the 35 valid orders
    topic: orders
    isolation: read_committed
    count: 35
    unique: key
    pass: "`orders` holds 35 committed orders, one per valid cart (read_committed)."
  - id: lines
    type: records
    title: A read_committed reader sees all 123 lines of those orders, and no others
    topic: order-items
    isolation: read_committed
    count: 123
    pass: "`order-items` holds the 123 committed lines of the 35 valid carts (read_committed)."
  - id: no-partial
    type: records
    title: Nothing from the 5 carts with an unknown sku is visible to a read_committed reader
    topic: order-items
    isolation: read_committed
    where: {cart_id: "~^c-(5|12|19|26|33)$"}
    count: 0
---

A checkout service reads shopping carts and turns each one into an order header
on `orders` plus one record per line item on `order-items`. Halfway through
item 3 of 4, the pricing lookup hits a SKU that was discontinued an hour ago
and raises an exception. By that point, the `orders` record and the first two
`order-items` records have already been sent to Kafka. Fulfilment starts
packing half an order that the customer never completed.

## One transaction, multiple topics

A Kafka **transaction** groups writes across any number of topics and
partitions so that downstream readers see either the entire group or none of
it:

```python
producer = Producer(kafkalab.client_config(
    transactional_id=kafkalab.PREFIX + "order-writer",
))
producer.init_transactions(30)

producer.begin_transaction()
try:
    producer.produce(ORDERS, ...)
    for item in cart["items"]:
        producer.produce(ORDER_ITEMS, ...)   # may raise halfway
    producer.commit_transaction(30)
except UnknownSku:
    producer.abort_transaction(30)
```

Contrary to what many developers expect, Kafka does **not** hold your records
in memory until commit. Records are appended to their partition logs as soon as
they are produced. What makes them atomic is the **control marker** the
transaction coordinator appends to every touched partition at the end:

```text
orders:      [ order c-4 ] [COMMIT] [ order c-5 ] [ABORT]
order-items: [ c-4 #0 ][ c-4 #1 ] [COMMIT] [ c-5 #0 ] [ABORT]
```

- When you call `commit_transaction()`, the broker writes a **commit marker**
  to every partition the transaction touched.
- When you call `abort_transaction()`, the broker writes an **abort marker**
  instead. The aborted records remain in the log, but consumers configured with
  `isolation.level=read_committed` skip them completely.
- While a transaction is still open, `read_committed` consumers pause at its
  first offset (the **Last Stable Offset**, or LSO) until a commit or abort
  marker arrives.

## What `transactional.id` actually names

`transactional.id` identifies a logical **writer** across restarts (for
example, `"order-writer"`), not a single transaction. Calling
`init_transactions()` once at startup registers that ID with the transaction
coordinator and automatically aborts any unfinished transaction left behind by
a previous crashed instance using the same ID.

Keep two rules in mind:
- **Reuse the same ID across restarts** of the same logical writer so recovery
  can clean up whatever the crashed instance left open.
- **Give concurrent writers distinct IDs** so they do not fence each other. In
  this lab, transactional IDs must start with `kafkalab.PREFIX`.

> [!WARNING]
> Aborting a transaction does not delete bytes from Kafka. A consumer running
> with `isolation.level=read_uncommitted` will still read and process aborted
> orders and line items. Transactions only protect readers that opt into
> `read_committed`.

## Common traps

- **Calling `commit_transaction()` after catching an error.** Committing
  finalizes whatever was already sent before the exception, publishing the
  exact half-written order you wanted to prevent.
- **Generating a random `transactional.id` on every startup.** It looks like it
  works in happy-path tests, but if the process crashes mid-transaction, the
  restarted instance gets a new ID and cannot abort the old open transaction.
- **Forgetting `init_transactions()` before `begin_transaction()`.** A
  transactional producer must register with the coordinator once at startup;
  calling `begin_transaction()` before initialization fails immediately.

## Try it

The starter writes each cart's order header and line items with a plain
idempotent producer and simply `continue`s when `price()` raises `UnknownSku`,
leaving partial orders on the topics.

Give the producer a stable `transactional_id` prefixed with `kafkalab.PREFIX`,
initialize transactions once at startup, and wrap each cart in a transaction
that commits when every line succeeds and aborts when a line fails.

### What to look for

Your output should report five aborted carts (`c-5`, `c-12`, `c-19`, `c-26`,
and `c-33`). Under `read_committed`, `orders` should contain exactly 35
committed orders and `order-items` exactly 123 committed lines, with zero
records from the five failed carts.

