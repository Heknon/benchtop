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

Checkout turns a cart into an order record on `orders` and one record per line
on `order-items`. A line can fail halfway: this cart has a product that was
discontinued an hour ago. By then the order and two of its lines are already
on the topics. Fulfilment ships two items of an order that was never placed.

## One transaction, two topics

A **transaction** groups records across topics and partitions so that they
become visible together, or not at all:

```python
producer = Producer(kafkalab.client_config(
    transactional_id=kafkalab.PREFIX + "order-writer"))
producer.init_transactions(30)

producer.begin_transaction()
producer.produce(ORDERS, ...)
producer.produce(ORDER_ITEMS, ...)      # may raise halfway
producer.commit_transaction(30)         # or abort_transaction(30)
```

The records of an open transaction are written to the partitions straight
away, like any others. What changes is what the broker writes at the end: a
**commit marker** or an **abort marker** in every partition the transaction
touched. A consumer with `isolation.level=read_committed` reads up to the
**last stable offset** (the first offset still part of an open transaction),
returns committed records and drops aborted ones. A consumer with the default
`read_uncommitted` sees all of them, aborted ones included.

## The transactional id

`transactional.id` names the writer, not the transaction. The client's
`TransactionManager` moves through `UNINITIALIZED`, `READY`, `IN_TRANSACTION`,
`COMMITTING_TRANSACTION` or `ABORTING_TRANSACTION`, and back to `READY`.
`init_transactions()` registers the id with the transaction coordinator and,
per the `transactional.id` documentation, guarantees "that transactions using
the same TransactionalId have been completed prior to starting any new
transactions": anything a previous instance with the same id left open is
finished first. Keep the id stable across restarts of the same writer, and
different for writers that run at the same time. In this lab, ids must start
with your run's prefix (`kafkalab.PREFIX`).

## Common traps

- **Committing after a failure.** `commit_transaction()` makes the partial
  order visible, exactly as if there were no transaction.
- **Reading with the default isolation level.** The aborted order and lines
  are on the topic; a `read_uncommitted` consumer processes them.
- **A random transactional id per start.** It works, but a restarted
  instance can no longer finish what the old one left open.

## Try it

The starter writes each cart's order and lines as it goes and stops at the
first unknown sku. Wrap each cart in a transaction, commit it when every line
is written and abort it when one fails.

### What to look for

Five `aborted` lines, for c-5, c-12, c-19, c-26 and c-33, and in the run's
panel 35 orders and 123 lines when read with read_committed.
