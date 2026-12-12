---
title: Nack, reject and requeue
summary: Drop messages that can never succeed, and retry the ones that failed for a passing reason.
kind: code
minutes: 7
sources:
- "metric:rabbitmq_global_messages_dead_lettered_rejected_total"
concepts: [nack-requeue]
assumes: [Manual acks survive a crash]
runtime: {timeout: 30}
broker:
  setup:
    queues:
    - {name: payments}
    publish:
    - {routing_key: payments, count: 20, json: {id: "pay-{n}", seq: "{n}", amount: "{n}0"}}
    - {routing_key: payments, count: 3, json: {id: "bad-{n}", seq: "10{n}", amount: "oops"}}
ledger:
  fail_ids: [pay-4, pay-11, pay-17]
  fail_until_s: 3
checks:
- id: valid-once
  type: ledger
  title: All 20 valid payments were charged, each exactly once
  applied: {count: 20, each_once: true, ids: [pay-4, pay-11, pay-17]}
  hint: "`pay-4`, `pay-11` and `pay-17` fail with 503 for the first few seconds. That's temporary: requeue them and they'll succeed later."
- id: invalid-never
  type: ledger
  title: The 3 malformed payments never reached the payment provider
  applied: {not_ids: [bad-1, bad-2, bad-3]}
- id: redeliveries
  type: stats
  title: "Few redeliveries: malformed messages weren't requeued, transient failures were retried with a pause"
  redelivered: {max: 25}
  hint: >-
    A message nacked with `requeue=True` goes straight back to the head of
    the queue and is redelivered at once. Do that with a message that can
    never succeed and it loops forever, thousands of times a second. Reject
    malformed messages with `requeue=False`, and pause briefly before
    requeueing a transient failure.
- id: empty
  type: messages
  title: "`payments` is empty at the end"
  queue: payments
  count: {max: 0}
  hint: Every message needs an answer, ack or reject. A message left unacked when the program exits goes back to the queue.
hints:
- "Malformed (the amount isn't a number): `ch.basic_reject(method.delivery_tag, requeue=False)`. The broker drops it, or dead-letters it if the queue has a DLX."
- "Transient (the provider answered 503): `time.sleep(0.5)` then `ch.basic_nack(method.delivery_tag, requeue=True)`."
---

When a consumer receives a message and cannot process it, calling
`basic_ack` would silently lose the work, while leaving it unacked forever
blocks the queue. Instead, AMQP gives you negative acknowledgements—and
forces you to answer one critical question: **should this message be
requeued?**

### `basic_reject` vs. `basic_nack`

| Call | Effect |
|---|---|
| `basic_reject(tag, requeue=False)` | Discard the message (or route it to a dead-letter exchange if configured). |
| `basic_nack(tag, requeue=True)` | Return the message to the queue, near the head, for redelivery. |
| `basic_nack(tag, multiple=True, ...)` | Apply the same decision to *every* unacked message up to `tag`. |

The only protocol difference is that `basic_reject` (standard AMQP 0-9-1)
acts on a single delivery, whereas `basic_nack` (a RabbitMQ extension) adds
`multiple=True`. The real engineering decision is `requeue=True` vs.
`requeue=False`, which depends entirely on **why** processing failed:

```text
  processing failed
     |-- Permanent (bad JSON, invalid field)
     |     --> basic_reject(tag, requeue=False)  [drop / DLX]
     |
     +-- Transient (503, DB timeout)
           --> pause, then basic_nack(tag, requeue=True)
```

### Permanent vs. transient failures

- **Permanent failure (poison message):** The payload is malformed, fails
  validation, or references a deleted record. Retrying it ten thousand times
  will fail ten thousand times. Reject it with `requeue=False`.
- **Transient failure:** A downstream API returned HTTP 503, or the database
  briefly timed out. Retrying a moment later is likely to succeed. Requeue
  it with `requeue=True`—but **never in a tight loop**.

> [!CAUTION]
> **Redelivery storms:** When you call `basic_nack(tag, requeue=True)`,
> RabbitMQ puts the message back near the head of the queue and redelivers
> it *immediately*. A consumer that blindly requeues every exception turns a
> single poison message into a tight loop running thousands of times per
> second—pegging CPU on both the broker and the consumer while starving
> healthy messages behind it.

Adding a short pause (`time.sleep(0.5)`) before requeueing a transient
failure stops the tight spin and gives the downstream time to recover. (In
production, delayed retry queues with TTL + dead-lettering are even better
because they avoid stalling the consumer thread while waiting.)

## Try it

The lab put 23 payments in queue `payments`: 20 valid and 3 malformed
(`amount: "oops"`). For the first 3 seconds of the run, the payment provider
(the ledger) also rejects three valid payments (`pay-4`, `pay-11`, `pay-17`)
with HTTP 503.

The starter currently catches `(Malformed, Unavailable)` together and calls
`basic_nack(..., requeue=True)` on both—causing the malformed messages to
loop until the 15-second guard stops the script.

Split the exception handling so that:

- `Malformed` payments are rejected with `requeue=False`,
- `Unavailable` payments pause briefly (e.g. `time.sleep(0.5)`) and are
  requeued with `requeue=True` until the provider recovers.

Click **Run** and verify all 20 valid payments are charged once with low
redeliveries.

> [!NOTE]
> Calling `requeue=False` on a queue with no dead-letter exchange (DLX)
> permanently deletes the message. In production you almost always attach a
> DLX so rejected messages are preserved for inspection—covered in the
> *Dead letters* module.

