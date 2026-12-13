---
title: The transactional outbox
summary: Write the event into an outbox table in the same database transaction as the business change, and publish it with a relay, so events exist exactly for committed changes.
kind: code
stage: options
minutes: 12
concepts: [outbox-cdc, idempotent-consumer]
assumes: [An idempotent sink]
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

A checkout service receives an order, inserts it into the `orders` table,
publishes an `OrderPlaced` event to Kafka, and then tries to reserve stock.
When the requested lamp is out of stock, the service rolls the database
transaction back. The order disappears from `orders`, but Kafka has no undo
button for a message that was already flushed. Fulfilment receives
`OrderPlaced` and tries to ship an order that does not exist.

And as the dual-write experiment showed, reversing the order (committing the
database first, then producing) only swaps phantom events for missing events
whenever a process crashes between the two writes.

## Step 1: Write the event into the same database transaction

The **transactional outbox** pattern eliminates the dual write by making the
database the *only* system written during the request. Instead of calling
`producer.produce()` inside `place_order()`, you insert the event into an
`outbox` table inside the exact same database transaction:

```python
db.execute("BEGIN")
db.execute("INSERT INTO orders VALUES (?, ?, ?)", ...)
db.execute(
    "INSERT INTO outbox (event_id, aggregate_id, payload) VALUES (?, ?, ?)",
    (event_id, order_id, payload),
)
reserve_stock(...)     # raises OutOfStock if unavailable
db.execute("COMMIT")   # or ROLLBACK: both rows vanish together
```

Now the order and its outgoing event share one atomic transaction:
- If stock reservation fails and rolls back, the `outbox` row rolls back with
  the order—zero phantom events.
- If the transaction commits, both the order and its `outbox` row are durably
  stored on disk—even if the process crashes one microsecond later.

## Step 2: Publish committed outbox rows with a relay

A separate **relay** reads committed, unpublished rows from `outbox` in
sequence order, produces them to Kafka, waits for broker acknowledgement, and
marks them published:

```text
┌──────────────────────────┐    ┌───────┐
│ DB Transaction (atomic): │    │       │   order-events
│  INSERT orders + stock   │───>│ Relay │──>(event_id hdr)
│  INSERT outbox (pub = 0) │    │       │        │
└──────────────────────────┘    └───────┘        v
                                           Idempotent sink
```

```python
rows = db.execute(
    "SELECT seq, event_id, aggregate_id, payload FROM outbox "
    "WHERE published = 0 ORDER BY seq LIMIT 100"
).fetchall()
for seq, event_id, aggregate_id, payload in rows:
    producer.produce(
        EVENTS,
        key=aggregate_id,
        value=payload,
        headers=[("event_id", event_id)],
    )
producer.flush(30)
db.execute("UPDATE outbox SET published = 1 WHERE seq <= ?", (rows[-1][0],))
```

Notice the ordering in the relay: it calls `producer.flush(30)` **before**
marking the rows `published = 1`. If the relay crashes between `flush()` and
the `UPDATE`, the next run will publish those rows a second time—meaning the
relay provides **at-least-once** delivery. Attaching a unique `event_id` header
lets downstream consumers deduplicate repeats using the idempotent-sink pattern
from earlier in this pack.

> [!TIP]
> Combining an atomic database outbox with an at-least-once relay and an
> idempotent consumer achieves an end-to-end **exactly-once effect** across a
> database and Kafka—without distributed two-phase commit.

In production, teams often replace the polling loop with a Change Data Capture
(CDC) source connector in Kafka Connect that tails the database's write-ahead
log directly. A single-message transform such as `ValueToKey` extracts the
order ID from each outbox row as the Kafka record key so all events for the
same order land in the same partition.

## Common traps

- **Inserting into `outbox` outside the order's transaction.** If the outbox
  insert auto-commits on its own, rolling back the order leaves the outbox row
  behind and brings phantom events right back.
- **Marking rows `published = 1` before `producer.flush()` succeeds.** If the
  process crashes or the broker rejects the send, those events are marked done
  and permanently lost.
- **Deleting outbox rows immediately after publishing.** Retaining published
  rows for a short window (and pruning them asynchronously) gives you an audit
  trail of every event announced and makes debugging relay issues far easier.

## Try it

The starter's `place_order()` produces `OrderPlaced` directly to `order-events`
inside the database transaction, before the stock check that rolls back 5
out-of-stock lamp orders.

1. In `place_order()`, replace the direct `producer.produce()` / `flush()` with
   an `INSERT` into the `outbox` table (generating a unique `event_id`, such as
   `str(uuid.uuid4())`, with `aggregate_id=req["order_id"]` and the JSON event
   payload).
2. Implement `relay()` to select unpublished outbox rows in `seq` order,
   produce each to `order-events` keyed by `aggregate_id` with an `event_id`
   header, flush the producer, and then mark those rows `published = 1`.

### What to look for

Your output should show 5 `rolled back` lines (for `o-6`, `o-14`, `o-22`,
`o-30`, and `o-38`). On `order-events`, there should be exactly 35 events—each
carrying an `event_id` header—matching the 35 committed rows in `orders`
one-to-one.

