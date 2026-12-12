---
title: Choosing an exchange type
summary: Pick the exchange and routing key design for real situations, and know what each choice costs.
kind: quiz
minutes: 5
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_exchange_type_topic.beam"
concepts: [exchange-types, topic-routing, default-exchange]
assumes: [Exchanges and bindings]
quiz:
  questions:
  - id: events
    prompt: >-
      The orders service emits `order.created`, `order.paid` and
      `order.cancelled`, for regions `eu`, `us` and `ap`. Today only billing
      consumes them; next quarter analytics wants everything and fraud wants
      only EU payments. What do you set up?
    options:
    - {id: topic, label: "One topic exchange `orders`, keys like `order.paid.eu`; each team binds the patterns it needs"}
    - {id: direct, label: "One direct exchange per event type, bound to billing"}
    - {id: default, label: "Publish straight to the `billing` queue through the default exchange; add more publishes when new teams arrive"}
    - {id: fanout, label: "A fanout exchange; consumers discard what they don't want"}
    answer: topic
    explanation: >-
      A topic exchange with a general-to-specific key lets each new consumer
      bind `order.#` or `order.paid.eu` without touching the publisher.
      Publishing to a queue by name couples the publisher to every consumer;
      fanout makes every consumer pay for every message.
  - id: broadcast
    prompt: Every instance of a service must drop its in-memory cache when prices change. What fits best?
    options:
    - {id: fanout, label: "A fanout exchange; each instance declares its own exclusive, auto-delete queue and binds it"}
    - {id: shared, label: "One shared queue that all instances consume from"}
    - {id: headers, label: "A headers exchange matching on `instance-id`"}
    - {id: default, label: "The default exchange, publishing once per instance"}
    answer: fanout
    explanation: >-
      A shared queue delivers each message to *one* consumer, so only one
      instance would drop its cache. A fanout exchange with one queue per
      instance gives every instance a copy, and exclusive auto-delete queues
      vanish when an instance stops.
  - id: competing
    prompt: You run 6 identical billing workers to process invoices faster. How many queues should they consume from?
    options:
    - {id: one, label: "One `billing` queue; the broker spreads messages across the 6 consumers"}
    - {id: six, label: "Six queues, one per worker, bound to the same key"}
    - {id: exchange, label: "Six queues behind a fanout exchange"}
    - {id: none, label: "None; workers should poll with `basic.get`"}
    answer: one
    explanation: >-
      Competing consumers on one queue share the work: each message goes to
      one worker. Six queues bound to the same key would give every worker a
      copy, and every invoice would be processed six times.
  - id: wildcard
    prompt: "A binding `audit.*` on a topic exchange. Which routing key does it match?"
    options:
    - {id: one, label: "`audit.login`"}
    - {id: deep, label: "`audit.login.failed`"}
    - {id: bare, label: "`audit`"}
    - {id: all, label: "All three"}
    answer: one
    explanation: "`*` matches exactly one word. `audit.#` would match all three."
  - id: cost
    prompt: At 50,000 msg/s, which choice most affects the broker's CPU per message?
    options:
    - {id: fanout-many, label: "A fanout to 30 queues: every message becomes 30 queue writes"}
    - {id: direct, label: "Using a direct exchange instead of a topic exchange with a handful of bindings"}
    - {id: name, label: "Long exchange names"}
    - {id: headers-unused, label: "Declaring a headers exchange that nobody publishes to"}
    answer: fanout-many
    explanation: >-
      Routing is cheap compared with what follows it: each copy is a separate
      enqueue, possibly a disk write and a delivery. Fan-out multiplies the
      work of every message. The exchange type matters far less than how
      many queues each message lands in.
---

No code in this lesson—instead, you will make the topology decisions that
engineers face before writing a single line of Pika. Before taking the quiz,
make sure three core design principles are solid in your head.

### 1. Picking the right exchange type

| Exchange | Routes on | Typical use |
|---|---|---|
| default (`""`) | exact queue name | quick tests, RPC replies to a known queue |
| `direct` | exact full routing key | commands to a specific worker pool |
| `topic` | dot-separated patterns (`*`, `#`) | domain events consumed by multiple teams |
| `fanout` | nothing (copies to all bound queues) | broadcasts where every listener needs every event |
| `headers` | message header values (`x-match`) | rare; unordered attribute routing |

When designing a **topic** exchange for domain events (like orders across
regions), structure keys from general to specific—for example
`<entity>.<action>.<region>`. New teams can then bind `order.#` (everything)
or `order.paid.eu` (one slice) without changing the publisher. Remember the
wildcard rules: `*` matches **exactly one word** (so `audit.*` matches
`audit.login`, not `audit` or `audit.login.failed`), while `#` matches **zero
or more words**.

### 2. Competing consumers vs. broadcast

One of the most important distinctions in RabbitMQ is **how many queues**
your consumers share:

```text
  Work sharing (1 queue)      Broadcast (fanout, N queues)
  [ billing ] -> worker 1     [ prices ] -+-> [ q-1 ] -> app 1
              -> worker 2                 +-> [ q-2 ] -> app 2
  (each msg -> ONE worker)    (each msg -> EVERY instance)
```

- **Want to scale work across identical workers?** Put all of them on **one
  shared queue** (*competing consumers*). RabbitMQ hands each message to
  exactly one worker. Giving each worker its own queue bound to the same key
  would duplicate every job across every worker.
- **Want every running instance to receive every message** (for example,
  dropping an in-memory cache when prices change)? Use a **fanout** exchange
  where each instance declares its own **exclusive, auto-delete queue** and
  binds it. When an instance shuts down, its temporary queue disappears
  automatically.

### 3. Where broker CPU actually goes

At high throughput (say 50,000 msg/s), it is tempting to worry about whether
a direct exchange is faster than a topic exchange. In reality, exchange
routing is cheap compared to what happens *after* routing: **enqueuing,
writing to disk, and delivering each copy**.

> [!IMPORTANT]
> **Fan-out multiplies work.** A single message fanned out to 30 queues
> becomes 30 separate queue writes, 30 index updates, and 30 deliveries.
> The number of queues each message lands in affects broker CPU far more
> than the exchange type or exchange name length.

Keep these principles in mind as you work through the five scenarios below,
and read each explanation afterward—even when you get the answer right.

