---
title: Manual acks survive a crash
summary: Ack after the work is done, so a crash puts unfinished messages back in the queue.
kind: code
minutes: 7
sources:
- "metric:rabbitmq_global_messages_delivered_consume_auto_ack_total"
- "course/evidence/amqp_basics.py"
concepts: [manual-acks, redelivery]
assumes: [Your first message]
runtime: {timeout: 40}
broker:
  setup:
    queues:
    - {name: invoices}
    publish:
    - {routing_key: invoices, count: 30, json: {id: "inv-{n}", seq: "{n}"}, properties: {message_id: "inv-{n}"}}
checks:
- id: all-applied
  type: ledger
  title: Every one of the 30 invoices was sent
  applied: {count: 30}
  hint: >-
    Some invoices were never sent. With `auto_ack=True` the broker forgets a
    message the moment it delivers it, so whatever the first worker had
    received but not processed when it crashed is gone.
- id: sequence
  type: sequence
  title: No invoice lost, none sent twice
  source: ledger
  field: seq
  expect: {from: 1, to: 30}
  duplicates: 0
- id: manual
  type: events
  title: Both workers consumed with manual acks
  event: consumer.created
  where: {queue: invoices, ack_required: true}
  count: {min: 2}
  hint: Leave `auto_ack` False and call `ch.basic_ack(method.delivery_tag)` after `send_invoice` returns.
- id: redelivered
  type: stats
  title: The messages the first worker hadn't finished were redelivered to the second
  redelivered: {min: 1}
  hint: With manual acks, a message delivered but not acked goes back to the queue when its channel closes, flagged `redelivered`.
- id: empty
  type: messages
  title: "`invoices` is empty at the end"
  queue: invoices
  count: {max: 0}
hints:
- "`basic_consume(queue, callback, auto_ack=False)` is the default; the starter turns it on."
- "Ack only after the side effect succeeded: `send_invoice(...)` then `ch.basic_ack(delivery_tag=method.delivery_tag)`."
- "Set a prefetch (`channel.basic_qos(prefetch_count=10)`) so one worker doesn't hold every message."
---

A queue exists to make sure work doesn't disappear when a worker process
crashes. Whether that actually holds depends on **when** RabbitMQ considers
a message "done" and deletes it.

### Auto-ack vs. manual ack

RabbitMQ supports two acknowledgement modes when consuming:

| Mode | When the broker deletes the message | If the worker crashes mid-job |
|---|---|---|
| `auto_ack=True` | The instant it writes the message to the TCP socket | Every delivered but unfinished message is **permanently lost** |
| Manual ack (`auto_ack=False`) | Only when the worker sends `basic_ack(delivery_tag)` | Unacked messages return to the queue and are **redelivered** |

With manual acks, every delivered message enters an **unacked** state until
your worker confirms the work is complete:

```text
  [ ready ] -(deliver)-> [ unacked ] -(basic_ack)-> deleted
       ^                      |
       +-(channel/conn dies)--+ (requeued, redelivered=True)
```

`auto_ack=True` has a second hidden trap: because the broker never waits for
acknowledgements, it pushes messages into the worker's TCP buffer as fast as
the network allows. A single crashing worker can take hundreds of buffered,
unprocessed messages down with it.

### The price of safety: at-least-once delivery

Manual acks give you **at-least-once** delivery—no message is lost on a
crash, because RabbitMQ keeps requeueing it until some consumer acks it.
The trade-off is the narrow window *after* your worker finishes the side
effect (charging a card, sending an invoice) and *before* its `basic_ack`
reaches the broker. If the worker crashes in that window, the message is
redelivered and processed a second time. You will explore how to handle
redeliveries and duplicates in the upcoming lessons.

### Manual acks with Pika's `channel.consume()`

The starter uses Pika's generator API `channel.consume(...)`, which yields
`(method, properties, body)` tuples (and `(None, None, None)` when
`inactivity_timeout` expires):

```python
channel.basic_qos(prefetch_count=10)
for method, properties, body in channel.consume("invoices", inactivity_timeout=2):
    if method is None:
        break
    do_work(body)
    channel.basic_ack(delivery_tag=method.delivery_tag)
```

Always call `basic_ack` **after** the side effect succeeds—never before.
Setting `basic_qos(prefetch_count=10)` also prevents one worker from pulling
the entire queue into memory at once (you'll dig into prefetch next).

## Try it

The lab pre-loaded 30 invoices into queue `invoices`. The starter runs two
workers back-to-back: `worker-1` intentionally crashes after sending 10
invoices, and `worker-2` starts up to finish the rest. Each worker sends an
invoice by posting to the lab's ledger.

Click **Run** first with the starter as-is—with `auto_ack=True`, `worker-1`
takes the remaining invoices down with it and they vanish. Then switch to
manual acks (`auto_ack=False`, the default), add a `prefetch_count`, and
ack each message after `send_invoice()` returns so all 30 invoices are sent
exactly once.

> [!NOTE]
> The starter simulates a crash by breaking out of the loop and closing
> the connection without acking—which is identical to what RabbitMQ sees
> when a worker process is killed (`SIGKILL`): the TCP socket closes, and
> the broker immediately requeues everything that consumer left unacked.

