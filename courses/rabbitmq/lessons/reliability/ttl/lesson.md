---
title: Message TTL and expiry
summary: Expire messages nobody consumed in time, and delete a queue nobody uses.
kind: code
minutes: 7
sources:
- "key:x-message-ttl"
- "key:x-expires"
- "metric:rabbitmq_global_messages_dead_lettered_expired_total"
concepts: [ttl-expiry, dead-lettering]
assumes: [Dead-letter exchanges]
runtime: {timeout: 30}
broker: {settle_s: 3}
checks:
- id: ttl
  type: queue
  title: "`reminders` has a message TTL of 2 seconds"
  where: {name: reminders, arguments: {x-message-ttl: 2000}}
  hint: "The TTL is an integer number of milliseconds: `x-message-ttl: 2000`. A string `\"2000\"` is rejected."
- id: dlx
  type: queue
  title: "`reminders` dead-letters to `reminders.dlx`"
  where: {name: reminders, arguments: {x-dead-letter-exchange: reminders.dlx}}
- id: expired
  type: messages
  title: All five reminders expired into `reminders.expired`, with reason `expired`
  queue: reminders.expired
  where: {death_reason: expired}
  count: {min: 5, max: 5}
  hint: Bind `reminders.expired` to the fanout exchange `reminders.dlx`, publish five messages to `reminders`, and wait longer than the TTL without consuming them.
- id: empty
  type: queue
  title: Nothing is left in `reminders`
  where: {name: reminders, messages: 0}
  hint: Wait at least 2 seconds after the last publish before your program exits.
- id: expires
  type: events
  title: "`session-tmp` was declared with a 3-second `x-expires`"
  event: queue.created
  where: {name: session-tmp, arguments: '~x-expires\W+signedint,3000\}'}
  count: {min: 1}
  noun: declarations of `session-tmp` with `x-expires` 3000
  hint: "Declare `session-tmp` with `arguments={'x-expires': 3000}`."
- id: deleted
  type: events
  title: "`session-tmp` deleted itself while your program ran"
  event: queue.deleted
  where: {name: session-tmp}
  count: {min: 1}
  noun: deletions of `session-tmp`
  hint: "Declare `session-tmp` with `arguments={'x-expires': 3000}`, never consume from it, and keep your program running for more than 3 seconds afterwards."
hints:
- "`queue_declare('reminders', durable=True, arguments={'x-message-ttl': 2000, 'x-dead-letter-exchange': 'reminders.dlx'})`."
- "Declare the DLX and its queue before you publish: `exchange_declare('reminders.dlx', 'fanout')`, `queue_declare('reminders.expired')`, `queue_bind('reminders.expired', 'reminders.dlx')`."
- "`time.sleep(4)` at the end covers both the 2 s message TTL and the 3 s queue expiry."
---

Not every message is worth processing if it arrives late. A "your driver is
outside" push notification, a live price quote, or a two-factor login code
becomes useless—or actively confusing—if a backlog delays it by ten minutes.
And on the broker side, applications that create temporary per-session or
per-client queues can leak thousands of abandoned queues when clients crash
without cleaning up.

RabbitMQ solves these two problems with two separate expiry mechanisms. They
sound similar, but they act on completely different objects:

- **Message TTL** expires *individual messages* that sit unconsumed for too
  long. When a message's time runs out, RabbitMQ removes it from the queue and
  dead-letters it with reason `expired` (or drops it silently if the queue has
  no dead-letter exchange).
- **Queue expiry** (`x-expires`) deletes the *entire queue* after it has gone
  unused for a set period—meaning no active consumers, no redeclarations, and
  no `basic.get` calls. Any messages still inside are discarded (not
  dead-lettered).

## Comparing the three settings

You can set a message TTL either across a whole queue or on a single published
message. If both are present, the **shorter** value wins.

| Mechanism | Argument / Property | Policy key | Type (in ms) |
|---|---|---|---|
| Message TTL (per queue) | `x-message-ttl` queue arg | `message-ttl` | integer (e.g. `2000`) |
| Message TTL (per message) | `expiration` property | none | string (e.g. `"2000"`) |
| Queue expiry | `x-expires` queue arg | `expires` | integer (e.g. `3000`) |

Watch the types: AMQP specifies `x-message-ttl` and `x-expires` as integers,
so passing `"2000"` as a queue argument is rejected by the broker. Conversely,
the per-message `expiration` property on `BasicProperties` must be a string.

## The head-of-line expiry trap

Per-message `expiration` has a subtle catch on classic queues: RabbitMQ only
checks whether a message has expired when it reaches the **head** of the queue.

```text
Queue head ──▶ [TTL: 4000 ms] [TTL: 500 ms] ◀── tail
                    │               │
             checked first    trapped behind head!
```

If a 500 ms message sits behind a 4,000 ms message, it cannot expire—or be
dead-lettered—until the message in front of it is consumed or expires. On this
cluster, that 500 ms message isn't dead-lettered until ~4.15 s.

> [!WARNING]
> Because of head-of-line blocking, avoid mixing different per-message
> `expiration` values in the same queue. When you set a **per-queue**
> `x-message-ttl`, every message shares the same lifetime, so the oldest
> message at the head always expires first.

## Try it

Update the starter script to exercise both kinds of expiry:

1. Declare a durable `fanout` exchange `reminders.dlx`, a durable queue
   `reminders.expired`, and bind them together.
2. Declare `reminders` with a **2-second** message TTL (`x-message-ttl: 2000`)
   and `x-dead-letter-exchange: "reminders.dlx"`. Leave the starter's loop that
   publishes 5 reminders and does not consume them.
3. Declare `session-tmp` with a **3-second** queue expiry (`x-expires: 3000`)
   and leave it unused.
4. Keep the program alive long enough (around 4–4.5 s) for both the messages
   to expire and `session-tmp` to delete itself before closing the connection.
