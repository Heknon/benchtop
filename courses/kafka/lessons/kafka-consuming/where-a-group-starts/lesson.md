---
title: Where a new group starts
summary: Launch a new consumer group that sends a confirmation for every order already on the topic, not only the ones that arrive after it starts.
kind: code
stage: failure
minutes: 7
concepts: [auto-offset-reset]
assumes: [The poll loop]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#AUTO_OFFSET_RESET_CONFIG
  - docs/evidence/client_failure_modes.py
kafka:
  topics:
    - name: orders
      partitions: 3
      seed: {count: 60, key: "o-{i}", value: '{{"order_id": "o-{i}"}}'}
  groups: [emails]
  during:
    - {at_s: 5, produce: {topic: orders, count: 10, key: "o-{60 + i}", value: '{{"order_id": "o-{60 + i}"}}'}}
runtime:
  timeout: 45
hints:
  - The new group has never committed an offset. Which setting decides where it begins, and what is its default?
  - Compare how many orders the topic held when your program started with how many confirmations it stored.
checks:
  - id: backlog
    type: compare
    title: Every order on `orders` got a confirmation, including the 60 written before the group existed
    topic: orders
    field: order_id
    sink: true
    pass: All 70 orders got exactly one confirmation, the 60 old ones and the 10 new ones.
  - id: committed
    type: group
    title: "`emails` committed offsets up to the end of `orders`"
    group: emails
    topic: orders
    committed: end
  - id: clean
    type: exit
    title: The program exits cleanly
---

The notifications team launches a new service that emails a confirmation for
every order. It works in testing: new orders get their email within a second.
In production it turns out the 60 orders placed this morning, before the
service started, never got one. Nothing failed; the consumer just never saw
them.

## A position nobody has stored

A consumer group remembers where it is by committing offsets. A group that has
never committed anything has no position, and the client has to pick one. That
is what `auto.offset.reset` decides. Its doc string in `ConsumerConfig.java`:

> What to do when there is no initial offset in Kafka or if the current offset
> does not exist any more on the server (e.g. because that data has been
> deleted)

| Value | A group with no committed offset starts at |
|---|---|
| `latest` (the default) | the end of each partition: only records written from now on |
| `earliest` | the log start: everything the topic still holds |
| `none` | nowhere: the consumer gets an error instead |

The Java client also accepts `by_duration:<ISO-8601 duration>`, a point in time
back from now. librdkafka spells `earliest` and `latest` also as `smallest` and
`largest`.

```text
orders p0:  [0][1][2] ... [19] | new records ->
             ^ earliest          ^ latest (default)
```

The lab's evidence script wrote 100 records, then started a new group with the
defaults: it read 0 of them.

The setting only applies when there is no committed offset (or the committed
one has been deleted by retention). Once the group has committed, it resumes
from there whatever `auto.offset.reset` says. So changing it on an existing
group changes nothing, and renaming a `group.id` throws the position away.

## Common traps

- **Trusting the default.** `latest` is right for a live dashboard that only
  cares about now, and wrong for anything that must handle every record.
- **Testing with a fresh topic.** If the topic is empty when the group starts,
  `latest` and `earliest` behave the same. The difference appears on the first
  deploy against real data.
- **Seeking to the beginning on every start** to "be safe". That reprocesses
  everything the group has already committed, on every restart.

## Try it

`orders` holds 60 orders when your program starts, and 10 more arrive five
seconds later. Make the new group `emails` store one confirmation for every
order on the topic.

### What to look for

70 confirmations, one per order. The run's panel shows `emails` committed at
the end of every partition.
