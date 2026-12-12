---
title: Orders that never arrived
summary: Orders placed during a deploy never got their confirmation emails.
kind: incident
stage: capstone
minutes: 15
concepts: [auto-offset-reset, consumer-groups]
assumes: [Where a new group starts]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#AUTO_OFFSET_RESET_CONFIG
  - target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh
tools: [victoriametrics:explore]
console:
  examples:
  - kafka-consumer-groups.sh --list
  - kafka-consumer-groups.sh --describe --group notifications
incident:
  duration_s: 900
  timeline:
    - at: 0
      load: 4
    - at: {min: 150, max: 420}
      fault: true
      set:
        notifications: {renamed: true, down_s: 90}
hints:
  - "List the consumer groups that read `orders`. Is there one you did not expect, or one that stopped?"
  - "`kafka_group_lag` has a `group` label. Compare the groups whose name starts with `notifications`."
  - "A group with no committed offsets starts where `auto.offset.reset` says: `earliest` reads the backlog, `latest` skips it."
quiz:
  questions:
    - id: start
      kind: time
      prompt: When did notifications go down for the deploy? (to the minute)
      tolerance_s: 60
      hint: Find where the emails stop, or where the `notifications` group's lag starts to climb.
    - id: cause
      prompt: Which of the three changes caused it?
      options:
        - {id: config, label: "the config cleanup, which changed the consumer group's settings"}
        - {id: template, label: "the template change, which fails for some orders"}
        - {id: logging, label: "the logging change, which drops errors on the floor"}
        - {id: none, label: "none of them: checkout lost those orders"}
      answer: config
      hint: Look at which groups exist now, and when each one committed its first offset.
      explanation: >-
        The cleanup renamed `group.id` from `notifications` to `notifications-v2` and
        dropped `auto.offset.reset=earliest`. The orders are all on `orders`; the old
        group still holds a committed offset from just before the deploy.
    - id: mechanism
      prompt: What is happening?
      options:
        - {id: latest, label: "The renamed group had no offsets and started at latest, past the orders placed during the deploy"}
        - {id: lost, label: "The orders written during the deploy were lost because no consumer was connected"}
        - {id: filtered, label: "The new template skips orders it cannot render and commits past them"}
        - {id: rebalance, label: "A rebalance on the old group handed its partitions to a member that crashed"}
      answer: latest
      hint: Kafka keeps records whether anyone reads them or not. Where does a brand-new group start?
      explanation: >-
        Committed offsets belong to a group id. A new id has none, so the consumer
        falls back to `auto.offset.reset`. Without the setting the default is
        `latest`: the first poll jumps to the end of each partition, and every order
        written while notifications was down is behind the new group's position
        forever. The old group's lag, frozen from the deploy on, is the record of
        what was skipped. On call: point the new group at the old group's offsets
        (`kafka-consumer-groups.sh --reset-offsets --to-offset`, or `--to-datetime`
        at the deploy time) and replay the gap, then make `auto.offset.reset` explicit
        in the config.
    - id: evidence
      kind: query
      backend: victoriametrics
      language: metricsql
      prompt: Write a query that compares the lag on `orders` of every group whose name starts with `notifications`.
      must_include: [kafka_group_lag, notifications]
      expect:
        top: {group: notifications}
        value: {gt: 300}
      mistakes:
        - pattern: "group\\s*=\\s*\"notifications-v2\""
          message: The new group is up to date. Compare it with the group it replaced.
        - pattern: emails_sent
          message: The email counter shows when emails stopped, not what was skipped. Use the groups' lag.
      hint: "Keep the `group` label, for example `sum by (group)(...)` with a regex on the group name."
      placeholder: sum by (group)(kafka_group_lag{topic="orders", group=~"..."})
      explanation: >-
        The old group `notifications` has no members after the deploy, so its lag grows
        with every order: on this lab 96 after 30 seconds, 345 after 90, 579 after
        two and a half minutes, about 4 a second. `notifications-v2` appeared when the
        service came back, at a lag of 1 to 3: it started at the end of the log and
        skipped everything in between. The old group's committed offsets are the first
        order that never got an email.
---

**#support, 09:40**: *"Orders placed between roughly 09:00 and 09:20 never got
confirmation emails. We shipped three changes to notifications this morning: a
template change, a logging change and a config cleanup."*

notifications reads `orders` in its own consumer group and sends one email per
order. This morning's deploy took it down for a minute or two and brought it back with
all three changes. Emails flow again now. The orders in between are on the topic, and
nobody got an email for them.

## How to investigate

- **Which groups read `orders`?** In the console, `kafka-consumer-groups.sh --list`
  shows every group. `--describe --group <name>` shows its offsets and lag.
- **What does each group's lag do over time?** `kafka_group_lag` in **Explore** has
  a `group` label; `orders_events_total{event="emails_sent"}` counts emails.
- **Where does a group start?** A group that never committed an offset starts where
  its `auto.offset.reset` points. Type `help` in the console for the read-only
  tools.

## Your job

1. Press **Start incident**. The platform runs normally for a few minutes; watch
   the notifications group. The incident runs for 15 minutes.
2. Find **when** it started, **where** the cause is and **what** is happening.
3. Prove it with a MetricsQL query in **Explore**.
