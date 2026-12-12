---
title: The transactional outbox
summary: Write the event into an outbox table in the same database transaction as the business change, and publish it with a relay, so events exist exactly for committed changes.
kind: code
stage: options
minutes: 12
concepts: [outbox-cdc, idempotent-consumer]
assumes: [The dual-write problem]
sources:
  - target/kafka-4.3.2-src/connect/transforms/src/main/java/org/apache/kafka/connect/transforms/ValueToKey.java
  - target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/ConnectorConfig.java
kafka:
  topics:
    - name: checkout-requests
      partitions: 1
      seed: {count: 40, key: "o-{i}", value: {order_id: "o-{i}", sku: '{"lamp" if i % 8 == 6 else ["mug", "tee", "cap"][i % 3]}', qty: "{1 + i % 3}"}}
    - {name: order-events, partitions: 2}
  groups: [checkout]
runtime:
  timeout: 60
hints:
  - "Five orders are rolled back because the lamp is out of stock. Which of the starter's writes does the rollback not undo?"
  - "If the event is a row in the same database, the rollback removes it with the order. Something then has to copy committed rows to Kafka."
  - "Mark an outbox row as published only after `flush()` reports that the broker has it."
checks:
  - id: events
    type: records
    title: "`order-events` holds one event per committed order: 35"
    topic: order-events
    count: 35
    unique: key
    headers: [event_id]
    pass: "`order-events` holds 35 events, one per committed order, each with its `event_id`."
  - id: no-phantoms
    type: records
    title: No event for the 5 rolled-back orders
    topic: order-events
    where: {key: "~^o-(6|14|22|30|38)$"}
    count: 0
    pass: None of the 5 rolled-back orders (o-6, o-14, o-22, o-30, o-38) has an event.
  - id: matches-table
    type: compare
    title: The events match the orders table one-to-one
    topic: order-events
    field: key
    sink: true
    sink_field: order_id
    pass: Every order in the table has its event, and every event its order.
---

The checkout service inserts the order, produces `OrderPlaced`, then reserves
stock. When the stock is not there, it rolls the transaction back. The order
is gone from the database; the event is not. Fulfilment picks an order that
does not exist. The previous lesson measured the other direction too: a crash
after the commit and before the produce loses the event.

## Put the event in the database

The **transactional outbox** pattern makes the event part of the business
transaction. Instead of producing, the service inserts a row into an `outbox`
table, in the same transaction as the order:

```python
db.execute("BEGIN")
db.execute("INSERT INTO orders VALUES (?, ?, ?)", ...)
db.execute("INSERT INTO outbox (event_id, aggregate_id, payload) VALUES (?, ?, ?)", ...)
reserve_stock(...)          # may raise
db.execute("COMMIT")        # or ROLLBACK: the outbox row goes with the order
```

Now the database is the only thing written in the request, and its
transaction is atomic: either the order and its event row both exist, or
neither does.

## The relay

A **relay** copies committed outbox rows to Kafka, in order, and marks them
published once the broker has acknowledged them:

```python
rows = db.execute("SELECT seq, event_id, aggregate_id, payload FROM outbox "
                  "WHERE published = 0 ORDER BY seq LIMIT 100").fetchall()
for seq, event_id, aggregate_id, payload in rows:
    producer.produce(EVENTS, key=aggregate_id, value=payload, headers=[("event_id", event_id)])
producer.flush(30)
db.execute("UPDATE outbox SET published = 1 WHERE seq <= ?", (rows[-1][0],))
```

A crash between `flush()` and the `UPDATE` publishes those rows again on
restart: the relay is at least once. That is why each event carries an
`event_id`, so consumers can drop the repeat as in the idempotent-sink lesson.

In production the relay is often not your code: a change-data-capture source
connector in Kafka Connect reads the database's log and writes each new outbox
row to a topic. Connectors take a chain of `transforms` (`ConnectorConfig`);
`ValueToKey`, which can "replace the record key with a new key formed from a
subset of fields in the record value", is the usual way to key events by the
order id so that one order's events stay in one partition.

## Common traps

- **Writing the outbox row in its own transaction.** It commits even when the
  order rolls back: a phantom event again.
- **Marking rows published before the broker acknowledges them.** A crash then
  loses events.
- **Deleting outbox rows as soon as they are sent.** Keep them for a while;
  they are the record of what was announced.

## Try it

The starter produces the event inside the database transaction, before the
stock reservation that can fail. Write the event to the `outbox` table in the
same transaction instead, and fill in `relay()` so that it publishes committed
rows, with an `event_id` header, and marks them published.

### What to look for

Five `rolled back` lines, and in the run's panel 35 events on `order-events`,
none for o-6, o-14, o-22, o-30 or o-38.
