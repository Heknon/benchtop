---
title: Idempotent consumers
summary: Messages can arrive twice. Make sure each invoice is still sent once.
kind: code
minutes: 10
sources:
- "metric:rabbitmq_global_messages_redelivered_total"
concepts: [at-least-once, redelivery]
assumes: [Manual acks survive a crash]
runtime: {timeout: 30}
ledger: {latency_ms: 100}
broker:
  settle_s: 3
  setup:
    queues:
    - {name: invoices}
    publish:
    - routing_key: invoices
      count: 80
      json: {id: "inv-{n}", amount: 120}
      properties: {content_type: application/json, message_id: "inv-{n}"}
  during:
  - {at_s: 2, action: close_connections, say: "closed your connection (a network blip); unacked messages go back to the queue"}
  - {at_s: 5, action: close_connections, say: "closed your connection (a network blip); unacked messages go back to the queue"}
  - {at_s: 8, action: close_connections, say: "closed your connection (a network blip); unacked messages go back to the queue"}
  - {at_s: 11, action: close_connections, say: "closed your connection (a network blip); unacked messages go back to the queue"}
  - {at_s: 14, action: close_connections, say: "closed your connection (a network blip); unacked messages go back to the queue"}
  - {at_s: 17, action: close_connections, say: "closed your connection (a network blip); unacked messages go back to the queue"}
checks:
- id: blip
  type: events
  title: Your consumer reconnected after the lab dropped its connection
  event: connection.created
  count: {min: 2}
  noun: connections opened
  hint: Keep the starter's reconnect loop; the point is to survive the redeliveries, not to avoid them.
- id: once
  type: ledger
  title: Each of the 80 invoices was applied exactly once
  applied: {count: 80, each_once: true}
  hint: >-
    Before applying, look the message id up in the store
    (`GET $LEDGER_URL/kv/<id>`: 200 means already done). After applying,
    record it (`PUT`), then ack. A redelivered invoice is then skipped.
- id: drained
  type: queue
  title: "`invoices` is empty at the end"
  where: {name: invoices, messages: 0}
hints:
- "`message_id` (or an id in the body) is your deduplication key. The publisher must set it; the broker never invents one."
- "`GET $LEDGER_URL/kv/inv-7` answers 404 if you haven't recorded it, 200 if you have. `PUT` with any body records it."
- "Order matters: check, apply, record, ack. If you record before applying, a crash in between loses the invoice."
---

Manual acknowledgements prevent message loss because your consumer only acks
*after* finishing the work. That creates an unavoidable window: what if the
network drops, the process crashes, or the broker closes the channel *after*
your consumer sent the invoice or charged the card, but *before* the
`basic.ack` reaches RabbitMQ? From the broker's perspective, "finished, ack
lost in flight" is indistinguishable from "crashed before starting"—so it
**redelivers** the message.

This is **at-least-once** delivery, and it is the strongest guarantee RabbitMQ
(or any message broker) can provide on its own. Effectively-once processing is
something your consumer builds on top, in one of two ways:

- **Naturally idempotent operations**: repeating the work produces the same
  result (for example, `UPDATE orders SET status = 'paid'`).
- **Deduplication by ID**: record each message's unique ID (such as
  `message_id` or a domain key like `invoice["id"]`) in a durable store—
  ideally in the same database transaction as the side effect—and skip any
  message whose ID you have already recorded.

```text
Message (id) ─▶ Seen in KV? ─yes─▶ skip & ack
                     │
                    no
                     ▼
                apply(msg) ─▶ PUT /kv/id ─▶ basic_ack
```

## Subtle traps to avoid

- **Do not trust `method.redelivered` to detect duplicates.** A message can
  arrive with `redelivered=True` even though no consumer ever processed it
  (the previous consumer crashed mid-flight). Conversely, a true duplicate can
  arrive with `redelivered=False` if a publisher retried after a lost confirm.
  Always deduplicate on the message's ID.
- **Order matters: check → apply → record → ack.** If you record the ID
  *before* applying and crash in between, the redelivered message will be
  skipped and the invoice will be silently lost.
- **Batched acks widen the duplicate window.** Acking every `N` messages with
  `multiple=True` boosts throughput, but leaves up to `N` already-applied
  messages unacked at any moment. A single connection drop redelivers the
  entire unacked batch.

> [!IMPORTANT]
> RabbitMQ never invents a deduplication key for you. The publisher must stamp
> a stable `message_id` (or domain ID in the payload) on every message so
> retries carry the exact same identifier.

## Try it

`invoices` starts with 80 invoices. The starter applies each one to the ledger
(100 ms latency), batches acks every 10 messages, and reconnects whenever the
connection drops. Every 3 seconds, the lab closes your connection—causing the
unacked invoices to be redelivered and billed twice.

Use the lab's key-value store at `$LEDGER_URL/kv/<key>` (standing in for your
database) to make the consumer idempotent:

1. Before calling `apply(invoice)`, send a `GET` request to
   `$LEDGER_URL/kv/<invoice["id"]>`. HTTP 200 means it was already applied
   (skip `apply`); HTTP 404 means it is new.
2. After `apply(invoice)` succeeds, send a `PUT` request (with any body) to
   `$LEDGER_URL/kv/<invoice["id"]>` to record it.
3. Keep the starter's reconnect loop and batch acking intact. **Run** verifies
   that you survived the connection drops and applied all 80 invoices exactly
   once.
