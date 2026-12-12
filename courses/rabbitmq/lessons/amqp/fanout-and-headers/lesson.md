---
title: Fanout and headers exchanges
summary: Broadcast to every bound queue, and route on message headers instead of the key.
kind: code
minutes: 6
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_exchange_type_headers.beam"
concepts: [exchange-types]
assumes: [Exchanges and bindings]
runtime: {timeout: 20}
broker:
  setup:
    queues:
    - {name: audit}
    - {name: cache}
    - {name: pdf-eu}
    - {name: urgent}
checks:
- id: fanout
  type: exchange
  title: A fanout exchange `broadcast` exists
  where: {name: broadcast, type: fanout}
- id: audit
  type: messages
  title: "`audit` got all 4 broadcasts, whatever their routing key"
  queue: audit
  count: {min: 4, max: 4}
  hint: A fanout exchange ignores the routing key and copies every message to every bound queue.
- id: cache
  type: messages
  title: "`cache` got the same 4"
  queue: cache
  count: {min: 4, max: 4}
- id: headers
  type: exchange
  title: A headers exchange `docs` exists
  where: {name: docs, type: headers}
- id: all-binding
  type: binding
  title: "`pdf-eu` is bound with `x-match: all` on format and region"
  where: {source: docs, destination: pdf-eu, arguments: {x-match: all, format: pdf, region: eu}}
- id: pdf-eu
  type: messages
  title: "`pdf-eu` got only the 2 documents that are PDFs *and* from the EU"
  queue: pdf-eu
  count: {min: 2, max: 2}
  hint: "With `x-match: any`, one matching header is enough. You want both."
- id: urgent
  type: messages
  title: "`urgent` got the 3 documents with `priority: high` *or* `sla: gold`"
  queue: urgent
  count: {min: 3, max: 3}
  hint: "Bind `urgent` with `x-match: any` and both headers."
hints:
- "`channel.exchange_declare('broadcast', exchange_type='fanout')`, then bind both queues with any key (it's ignored)."
- "A headers binding puts the match in the binding's arguments: `arguments={'x-match': 'all', 'format': 'pdf', 'region': 'eu'}`."
- "For `urgent`: `arguments={'x-match': 'any', 'priority': 'high', 'sla': 'gold'}`."
---

Direct and topic exchanges both inspect the routing key. RabbitMQ's other
two built-in exchange types handle the two opposite extremes: when you don't
want key matching at all, and when a single flat string key isn't expressive
enough.

### Fanout: broadcast to everyone

A **fanout** exchange ignores the routing key completely and copies every
published message to **every** queue bound to it.

```text
  publisher --(any key)--> [ broadcast (fanout) ]
                              |---> [ audit ]
                              +---> [ cache ]
```

Use fanout whenever every subscriber must see every event: cache
invalidations across all web nodes, live configuration reloads, or tapping
an audit copy of a stream. Because RabbitMQ skips key matching entirely,
fanout has the lowest routing overhead of any exchange type—though keep in
mind that copying one message into *N* queues still costs *N* queue writes.

In Pika, you can omit `routing_key` (or pass anything) when binding to a
fanout exchange:

```python
channel.exchange_declare("broadcast", exchange_type="fanout")
channel.queue_bind("audit", "broadcast")
```

### Headers: route on unordered attributes

Sometimes the fields you want to route on don't fit a clean left-to-right
hierarchy—for instance, documents tagged with any mix of `format`, `region`,
`priority`, and `sla`. Encoding optional attributes into a topic key forces
awkward placeholders like `pdf.eu.none.gold`.

A **headers** exchange ignores the routing key and inspects the message's
`headers` dictionary instead (passed in `pika.BasicProperties(headers=...)`).
The matching rule lives in the **binding's** `arguments` dictionary,
controlled by the special `x-match` key:

| `x-match` | Message matches when |
|---|---|
| `"all"` | **every** listed header is present with the exact same value |
| `"any"` | **at least one** listed header matches |

```python
channel.exchange_declare("docs", exchange_type="headers")
channel.queue_bind(
    queue="pdf-eu",
    exchange="docs",
    arguments={"x-match": "all", "format": "pdf", "region": "eu"},
)
```

> [!NOTE]
> Headers exchanges are rare in production. Evaluating header tables on
> every message is slower than topic matching, and values must match in both
> value and type (e.g., `"1"` does not match `1`). Prefer a well-designed
> topic key unless your routing attributes truly have no fixed order.

## Try it

The lab has already declared four queues: `audit`, `cache`, `pdf-eu`, and
`urgent`. The starter publishes four broadcasts to `broadcast` (with
different routing keys) and five documents with headers to `docs`.

Complete the two `TODO`s:

1. Declare a **fanout** exchange named `broadcast` and bind `audit` and
   `cache` to it so both get all 4 broadcasts.
2. Declare a **headers** exchange named `docs` and bind:
   - `pdf-eu` to match documents with `format: pdf` **and** `region: eu`;
   - `urgent` to match documents with `priority: high` **or** `sla: gold`.

Click **Run** and verify that each queue receives only the messages matching
its rules.

