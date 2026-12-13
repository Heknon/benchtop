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
        The config cleanup is the culprit: it renamed `group.id` from `notifications`
        to `notifications-v2` and removed the explicit `auto.offset.reset=earliest`
        setting. The template and logging changes are red herrings, and `checkout`
        never dropped any orders—every missing order is still sitting intact on the
        `orders` topic, right after the old `notifications` group's last committed
        offsets.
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
        Kafka stores committed offsets per `group.id` in `__consumer_offsets`, not per
        service binary. When the deploy renamed the group to `notifications-v2`, Kafka
        treated it as a brand-new consumer group with no committed offsets and fell
        back to `auto.offset.reset`. Because the cleanup removed `earliest`, the client
        used Kafka's default of `latest`: on its first poll, `notifications-v2` jumped
        straight to the current log end of every partition, permanently skipping every
        order written during the deploy outage. Meanwhile, the abandoned `notifications`
        group kept its last pre-deploy committed offsets, giving you an exact bookmark
        for where emails stopped. Immediate remediation: stop `notifications-v2`, reset
        its offsets to match the old group's committed offsets (or to the deploy
        timestamp with `kafka-consumer-groups.sh --reset-offsets --to-offset` /
        `--to-datetime`), and restart to replay the skipped orders (ensuring email
        sends are deduplicated by `order_id` if any overlap exists). Long-term
        prevention: treat `group.id` as persistent state that requires an explicit
        offset-migration plan before renaming, always set `auto.offset.reset`
        explicitly in config, and alert on unexpected or newly empty consumer groups.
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
        `sum by (group)(kafka_group_lag{topic="orders", group=~"notifications.*"})`
        puts both groups side by side. After the deploy, the old `notifications` group
        has zero active members, so its committed offsets freeze and its lag grows at
        the full order rate (~4 records/s: 96 after 30 s, 345 after 90 s, 579 after
        two and a half minutes on this lab). When the service comes back,
        `notifications-v2` appears immediately at a lag of 1 to 3—proving it started at
        the tail of `orders` and never drained the backlog accumulated while the
        service was down.
---

**#support, 09:40**: *"Customers who placed orders during the morning deploy window
never got confirmation emails. Emails are going out again now, and nobody sees errors
in the logs. We shipped three changes to `notifications` in that deploy: an email
template update, a logging refactor, and a config cleanup."*

`notifications` consumes `orders` in its own consumer group and sends one confirmation
email per order. This morning's deploy took the service down for roughly a minute and
a half, then brought it back with all three changes. New orders are getting emails
again, and the missing orders are still present on `orders`, yet no confirmation was
ever sent for the gap.

## How to investigate

- **Pinpoint the outage window.** In **Explore**, compare
  `orders_events_total{event="emails_sent"}` against incoming traffic on `orders`
  (`kafka_partition_high_watermark{topic="orders"}`) to see exactly when emails
  stopped, when they resumed, and whether orders kept arriving the entire time.
- **Audit consumer groups on `orders`.** In the console, run
  `kafka-consumer-groups.sh --list` and `kafka-consumer-groups.sh --describe
  --group <name>`. Check which groups exist, whether they have active members, and
  where each group's committed offsets sit relative to the log end.
- **Track consumer lag by group over time.** Plot `kafka_group_lag{topic="orders"}`
  broken down by `group` in **Explore**. Comparing how each group's lag behaves
  before, during, and after the restart helps distinguish a crashed consumer, a
  filtering bug, and an offset-tracking issue. Type `help` in the console for all
  available read-only tools.

## Your job

1. Press **Start incident**. The platform runs normally for a few minutes before the
   deploy triggers; watch the `notifications` service and its consumer group state.
   The incident runs for 15 minutes.
2. Determine **when** the outage began, **which** change caused it, and **what**
   mechanism left those orders unemailed.
3. Prove your diagnosis with a MetricsQL query in **Explore**.
