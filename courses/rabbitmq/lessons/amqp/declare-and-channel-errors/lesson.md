---
title: Declares, arguments and channel errors
summary: Survive an existing queue with different arguments, and a channel the broker closed.
kind: code
minutes: 8
sources:
- "course/evidence/amqp_basics.py"
concepts: [declare-equivalence, channel-errors]
assumes: [Your first message]
runtime: {timeout: 20}
broker:
  setup:
    queues:
    - {name: orders, arguments: {x-max-length: 1000}}
checks:
- id: exit
  type: exit
  title: The program finishes without an exception
- id: orders
  type: messages
  title: All 20 orders reached `orders`
  queue: orders
  count: {min: 20, max: 20}
  hint: "Declaring `orders` without `x-max-length` fails with `406 PRECONDITION_FAILED - inequivalent arg`. Declare it with the same arguments, or passively."
- id: legacy
  type: messages
  title: "All 5 messages reached `legacy`, which your program created"
  queue: legacy
  count: {min: 5, max: 5}
  hint: >-
    A failed passive declare closes the channel. Every later call on that
    channel raises `ChannelWrongStateError`. Open a new channel after a
    channel error.
- id: unchanged
  type: queue
  title: "`orders` still has its `x-max-length` of 1000"
  where: {name: orders, arguments: {x-max-length: 1000}}
hints:
- "After catching `ChannelClosedByBroker`, `channel = connection.channel()` gives you a fresh channel on the same connection."
- "`queue_declare('orders', durable=True, arguments={'x-max-length': 1000})` matches the existing queue; `queue_declare('orders', passive=True)` only checks that it exists."
---

Declaring a queue in AMQP looks deceptively like "create if missing,
otherwise ignore." In reality, `queue_declare` is a **strict assertion**:
*"make sure this queue exists with these exact flags and arguments."*

### Declare equivalence (`406 PRECONDITION_FAILED`)

If a queue already exists and your declaration disagrees on **any**
setting—`durable`, `exclusive`, `auto_delete`, `x-queue-type`,
`x-max-length`, or `x-dead-letter-exchange`—RabbitMQ rejects the call with
a `406 PRECONDITION_FAILED` error:

```text
406 PRECONDITION_FAILED - inequivalent arg 'x-max-length'
for queue 'orders': received none, current is '1000'
```

If you only want to check whether a queue already exists *without* creating
it or matching its arguments, pass `passive=True`:

- If the queue exists, `queue_declare(name, passive=True)` succeeds.
- If it does not exist, RabbitMQ raises `404 NOT_FOUND`.

### How AMQP channel errors behave

Both `404 NOT_FOUND` and `406 PRECONDITION_FAILED` are **channel errors**.
When a channel error occurs, RabbitMQ **closes that channel**—while leaving
the underlying TCP connection open and healthy:

```text
  TCP Connection (stays open)
    |-- Channel 1 --(404 or 406)--> CLOSED by broker (dead)
    +-- Channel 2 = connection.channel()  <-- fresh, ready!
```

This has two immediate consequences in Pika:

1. **A closed channel stays closed forever.** Catching
   `pika.exceptions.ChannelClosedByBroker` does *not* revive `channel`. Any
   further call on that same channel object immediately raises
   `ChannelWrongStateError`.
2. **Recover by opening a new channel** on the existing connection:

```python
try:
    channel.queue_declare("legacy", passive=True)
except pika.exceptions.ChannelClosedByBroker:
    channel = connection.channel()  # open a fresh channel
    channel.queue_declare("legacy", durable=True)
```

> [!IMPORTANT]
> **Why this bites in production:** Adding `x-max-length` or a dead-letter
> exchange directly to a queue's declaration breaks every other service that
> declares the same queue without those exact arguments. Using **RabbitMQ
> policies** avoids `406` collisions altogether, because policy settings
> are applied dynamically and are not part of the queue's declaration
> arguments (covered in the *Dead letters* module).

## Try it

The lab has pre-created queue `orders` with `arguments={"x-max-length": 1000}`
(and has *not* created `legacy`).

Click **Run** first as-is to watch the starter hit **two** separate errors:

1. After `queue_declare("legacy", passive=True)` fails with `404`, the
   `except` block tries to reuse the dead channel (`ChannelWrongStateError`).
   Open a fresh channel with `connection.channel()` before declaring `legacy`.
2. `queue_declare("orders", durable=True)` fails with `406` because it omits
   `x-max-length`. Declare `orders` with matching `arguments={"x-max-length": 1000}`
   (or check it with `passive=True`).

Fix both so all 20 messages reach `orders`, all 5 reach `legacy`, and the
script exits cleanly.

