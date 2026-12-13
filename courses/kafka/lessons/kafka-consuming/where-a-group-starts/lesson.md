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
      seed: {count: 60, key: "o-{i}", value: {order_id: "o-{i}"}}
  groups: [emails]
  during:
    - {at_s: 5, produce: {topic: orders, count: 10, key: "o-{60 + i}", value: {order_id: "o-{60 + i}"}}}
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

The notifications team launches a new `emails` service that sends an order
confirmation for every record on `orders`. Staging looks great: every test
order placed after the service boots gets an email in under a second. Then they
deploy to production at noon—and discover that the 60 orders placed earlier
that morning never received a confirmation. No errors were logged, and the
consumer never saw them.

## When a group has no saved position

Normally, when a consumer joins a group, it asks the broker: "What offset did
this group last commit for each of my partitions?" It then resumes from that
saved checkpoint.

A brand-new `group.id` has never committed anything, so the broker has no
position on file. (The same thing happens if a group's old committed offset has
since been deleted by topic retention.) In either case, the consumer must fall
back to `auto.offset.reset` to decide where to place its initial fetch
position:

| Value | Where a group with no valid committed offset starts |
|---|---|
| `latest` (default) | The log end of each partition—only records written *after* the group joins |
| `earliest` | The log start of each partition—all retained history plus new records |
| `error` (or `none` in Java) | Nowhere—the client surfaces an error so your code decides what to do |

Some clients also support `by_duration:<ISO-8601 duration>` to start a fixed
window back from now, and librdkafka accepts `smallest` and `largest` as
aliases for `earliest` and `latest`.

```text
orders p0:  [0][1][2] ... [19] | new records ->
             ^                   ^
             earliest            latest (default)
```

With the default `latest`, the new `emails` consumer jumped straight past all
60 existing orders to the end of each partition and waited for fresh traffic.

> [!NOTE]
> `auto.offset.reset` is a fallback, not a permanent starting rule. Once a
> group commits an offset on a partition, it resumes from that committed offset
> on every future restart—regardless of what `auto.offset.reset` is set to.
> Changing `auto.offset.reset` on an existing group does nothing, whereas
> renaming `group.id` creates a brand-new group with no saved offsets.

## Common traps

- **Trusting the `latest` default for backfill-sensitive services.** `latest`
  makes sense for a live metrics ticker that only cares about what happens
  from now on. For email confirmations, billing, or search indexing, `latest`
  silently drops every record written before the first deploy.
- **Testing only against an empty topic.** If you create a fresh topic and
  start the consumer before producing test records, `latest` and `earliest`
  behave identically. The bug stays hidden until you deploy against a topic
  that already holds production data.
- **Hard-coding a `seek` to the beginning on every startup.** Calling `seek()`
  to offset 0 to "be safe" overrides the group's committed offsets on every
  restart and reprocesses the entire topic history every time a pod recycles.

## Try it

`orders` already holds 60 orders when your program starts, and 10 more orders
arrive five seconds later. Update the starter's consumer configuration so the
new `emails` group processes all 60 existing orders *and* the 10 new ones,
storing one confirmation per order via `kafkalab.sink()`.

### What to look for

Your run should store 70 confirmations—one for every order on the topic. In the
run panel, the `emails` group should show committed offsets at the end of all
three partitions.
