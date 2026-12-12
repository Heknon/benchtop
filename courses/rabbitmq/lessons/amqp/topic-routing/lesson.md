---
title: Topic routing with wildcards
summary: Route log events by region, service and level with `*` and `#`.
kind: code
minutes: 8
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_db_topic_exchange.beam"
concepts: [topic-routing, bindings]
assumes: [Exchanges and bindings]
runtime: {timeout: 20}
broker:
  setup:
    exchanges:
    - {name: logs, type: topic}
    queues:
    - {name: eu-all}
    - {name: errors}
    - {name: billing}
checks:
- id: eu
  type: messages
  title: "`eu-all` gets every EU event (6), at any depth"
  queue: eu-all
  count: {min: 6, max: 6}
  hint: "`eu.*` matches `eu.billing` but not `eu.billing.info`. Which wildcard matches any number of words?"
- id: eu-only
  type: messages
  title: "...all of them start with `eu.`"
  queue: eu-all
  where: {routing_key: "~^eu\\."}
  count: {min: 6}
- id: errors
  type: messages
  title: "`errors` gets every `<region>.<service>.error` event (6)"
  queue: errors
  count: {min: 6, max: 6}
  hint: "`*.error` matches two-word keys only. These keys have three words, and the level is the last one."
- id: errors-only
  type: messages
  title: "...and only errors"
  queue: errors
  where: {routing_key: "~\\.error$"}
  count: {min: 6}
- id: billing
  type: messages
  title: "`billing` gets every billing event (5), including `eu.billing.debug.trace`"
  queue: billing
  count: {min: 5, max: 5}
  hint: "`*.billing.*` needs exactly one word after `billing`. One key has two."
- id: billing-only
  type: messages
  title: "...and nothing from other services"
  queue: billing
  where: {routing_key: "~^[^.]+\\.billing(\\.|$)"}
  count: {min: 5}
- id: published
  type: stats
  title: All 12 events were published
  published: {min: 12, max: 12}
hints:
- "A topic routing key is words separated by dots. In a binding, `*` matches exactly one word and `#` matches zero or more."
- "`eu.#` for the region, `*.*.error` for the level."
- "For billing at any depth: `*.billing.#`."
---

Direct exchanges require an exact match on the entire routing key. That gets
tedious fast when events carry several dimensions—say region, service, and
severity level. With 3 regions, 5 services, and 4 levels, a team that wants
"all errors everywhere" would have to maintain 15 separate direct bindings
and update them every time a new service or region launches.

### Pattern matching with `*` and `#`

A **topic** exchange solves this by treating routing keys as dot-separated
words, conventionally ordered from general to specific:
`<region>.<service>.<level>` (for example, `eu.billing.error`).

Bindings on a topic exchange can use two wildcards:

- `*` (star) matches **exactly one word**—never zero, never two.
- `#` (hash) matches **zero or more words**, across any number of dots.

| Binding pattern | Matches | Does not match |
|---|---|---|
| `eu.*.error` | `eu.billing.error` | `eu.error`, `eu.billing.db.error` |
| `eu.#` | `eu`, `eu.billing`, `eu.billing.db.error` | `us.billing` |
| `*.billing.#` | `eu.billing`, `us.billing.error`, `eu.billing.debug.trace` | `billing.error` |
| `#` | every routing key (acts like fanout) | nothing |

Look at how one published message fans out across independent teams:

```text
  key: "eu.billing.error"
             |
             v
     [ logs (topic) ]
       |-- "eu.#"        --> [ eu-all ]
       |-- "*.*.error"   --> [ errors ]
       +-- "*.billing.#" --> [ billing ]
```

A single event lands in all three queues—and if a fourth team later wants
`us.shipping.*`, they add one binding without touching the publisher.

### Designing topic keys in production

Topic exchanges are the workhorse for event-driven architectures. Because
publishers describe *what happened* in the key and consumers choose their
own slice, new consumers can subscribe at any time.

> [!WARNING]
> A wrong wildcard pattern never raises an error. If you bind `*.error`
> expecting to catch `eu.billing.error`, RabbitMQ happily creates the
> binding—and silently routes zero three-word keys to your queue. Always
> check word counts carefully, especially when some events have deeper keys
> like `eu.billing.debug.trace`.

Compared to direct exchanges, topic routing traverses a trie instead of a
hash table, so it uses slightly more CPU per message. In practice that
difference only shows up at very high message rates with thousands of
distinct bindings.

## Try it

The lab has already declared the topic exchange `logs` and three queues:
`eu-all`, `errors`, and `billing`. The starter binds all three with broken
patterns and then publishes twelve events—including the four-word key
`eu.billing.debug.trace`.

Fix the three `queue_bind` calls so that:

- `eu-all` receives every event from region `eu`, regardless of depth;
- `errors` receives every three-word `<region>.<service>.error` event;
- `billing` receives every event from the `billing` service, including
  `eu.billing.debug.trace`.

Hit **Run** and check that each queue gets the exact set of events it asked
for.

> [!NOTE]
> Bindings are idempotent: binding the same queue with the same key twice
> creates one binding. In a long-lived broker, removing a mistaken binding
> requires `queue_unbind`; here each run starts in a fresh vhost, so you can
> just edit and re-run.

