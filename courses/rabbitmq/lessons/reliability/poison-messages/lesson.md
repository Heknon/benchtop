---
title: Poison messages
summary: Stop one message that can never be processed from looping forever, and park it.
kind: code
minutes: 10
sources:
- "metric:rabbitmq_global_messages_redelivered_total"
- "course/evidence/amqp_basics.py"
concepts: [poison-messages, nack-requeue, dead-lettering]
assumes: [Nack, reject and requeue]
runtime: {timeout: 25}
ledger: {poison_ids: [pay-7]}
broker:
  setup:
    queues:
    - {name: payments}
    - {name: payments.parking}
  during:
  - at_s: 2
    action: publish
    routing_key: payments
    count: 20
    json: {id: "pay-{n}", amount: 25}
    properties: {content_type: application/json, message_id: "pay-{n}"}
    say: published 20 payments to `payments`
checks:
- id: bounded
  type: stats
  title: Redeliveries stayed small (at most 5)
  redelivered: {max: 5}
  hint: "`basic_nack(requeue=True)` puts a failing message straight back at the head of the queue, and it fails again at once. That's the loop."
- id: parked
  type: messages
  title: "`pay-7` is parked in `payments.parking`, once"
  queue: payments.parking
  where: {json: {id: pay-7}}
  count: {min: 1, max: 1}
  hint: After the last attempt, publish the message to `payments.parking` and ack the original.
- id: attempts
  type: ledger
  title: "`pay-7` was attempted at most 3 times, and every other payment was applied"
  applied: {count: 19, not_ids: [pay-7]}
  attempts: {max: 3}
  hint: Count attempts in a message header (say `x-attempts`) and give up after the third.
- id: empty
  type: queue
  title: "`payments` is empty at the end"
  where: {name: payments, messages: 0}
- id: exit
  type: exit
  title: The program finished on its own, before the timeout
  hint: A poison loop never goes quiet, so a consumer waiting for an idle queue never stops.
hints:
- "Classic queues don't count deliveries for you. Carry the count in the message: read `properties.headers.get('x-attempts', 0)`."
- "To retry: `basic_publish('', 'payments', body, BasicProperties(headers={'x-attempts': n + 1}, ...))`, then `basic_ack` the original."
- "After the third failure, publish to `payments.parking` instead, and ack."
---

A **poison message** is a message your consumer will never be able to process:
corrupted JSON, a missing foreign key, or a payment the downstream API rejects
with HTTP 422. The instinctive error handler turns one bad message into a
production incident:

```python
except Exception:
    ch.basic_nack(method.delivery_tag, requeue=True)  # "try again later"
```

`requeue=True` does not mean "later." RabbitMQ puts the message straight back
at the **head** of the queue and delivers it again immediately. It fails
again, gets requeued again, and loops tens of thousands of times per second—
pegging consumer CPU, flooding logs, and starving healthy messages behind it.
Every redelivery arrives with `method.redelivered = True`, and a sudden spike
in the broker's redelivery rate is the classic dashboard symptom of a poison
loop.

## Capping retries and parking the rest

The fix is to **bound the number of attempts** and **park** anything that
still fails: move the bad message to a separate parking (or dead-letter) queue
for human inspection, ack the original, and keep processing healthy traffic.

Classic queues do not count how many times a message has been delivered
(quorum queues do, via `x-delivery-limit`). On a classic queue, your consumer
tracks the count itself:

```text
payments ──▶ Consumer ──ok──▶ basic_ack
                │
               fail
                ▼
         attempts < 3?
         ├─ yes ─▶ republish to payments (x-attempts+1)
         └─ no  ─▶ publish to payments.parking
                │
                ▼
         basic_ack original
```

There are three common ways to handle failures on classic queues:

| Strategy | How it works | Trade-off |
|---|---|---|
| Header counter | Republish with `x-attempts + 1` and ack the original | Simple; retries go to the back of the queue immediately |
| `x-death` retry loop | Route failures through a TTL queue + DLX (next lesson) | Adds a pause between attempts |
| Park immediately | Send known permanent errors (like HTTP 4xx) straight to parking | Saves wasted retries, requires classifying errors |

## Carrying state in Pika headers

In Pika, a freshly published message may have `props.headers` set to `None`,
so read the counter safely with `(props.headers or {}).get("x-attempts", 0)`.
When republishing a retry or parking a message with `basic_publish`, build a
new `pika.BasicProperties` containing the updated `headers` (and preserve
useful fields like `content_type`, `message_id`, and `delivery_mode`). Then
call `basic_ack` on the original delivery so RabbitMQ removes it from the
queue.

## Try it

The lab publishes 20 payments to `payments`. The downstream ledger permanently
rejects `pay-7` with HTTP 422 while accepting the other 19. The starter nacks
failures with `requeue=True`, trapping itself in an infinite loop until the
run times out.

Update the starter's error handler so that:

1. Each payment gets at most **3** total attempts, tracked via a message
   header such as `x-attempts`.
2. Before the limit is reached, republish the payment to `payments` with the
   incremented counter and ack the original.
3. On the third failure, publish the payment to `payments.parking` and ack the
   original.
4. All 19 valid payments are applied to the ledger, redeliveries stay low, and
   the consumer exits cleanly once the queue is quiet.

> [!NOTE]
> Republishing and then acking is not atomic: if the consumer crashes between
> the two calls, the message exists twice. Enabling publisher confirms on the
> republish guarantees nothing is lost, and deduplication handles the rare
> duplicate (see *Idempotent consumers*).
