---
title: Retention deletes unread data
summary: Take a consumer group offline for longer than its topic's retention and measure what it never sees.
kind: experiment
stage: failure
minutes: 10
concepts: [retention, offsets]
assumes: [Offsets, log start and log end]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#RETENTION_MS_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#RETENTION_BYTES_CONFIG
tools: [victoriametrics:explore]
experiment:
  hypothesis: A consumer group that comes back after 40 s offline, on a topic that keeps records for 15 s, still reads every record written while it was away.
  steady_state:
    backend: victoriametrics
    query: 'max(orders_trial{trial="retention",metric="gap"})'
    label: log start minus committed offset (records)
    threshold: 0
  baseline_s: 30
  inject: {lab: {trial: retention, rate: 10, retention_ms: 15000, segment_ms: 2000, read_s: 10, down_s: 40}}
  duration_s: 100
  recovery_s: 20
quiz:
  questions:
    - id: skipped
      kind: value
      prompt: How many records did the group never read? (The line's final value, after the group came back.)
      window: [110, 130]
      options:
        - {id: none, label: "None", max: 0.5}
        - {id: few, label: "1 to 100", min: 0.5, max: 100}
        - {id: hundreds, label: "100 to 400", min: 100, max: 400}
        - {id: all, label: "400 or more", min: 400}
      hint: Read the flat stretch at the end of the fault window, after the line stops climbing.
      explanation: >-
        The group committed offset 100 and stayed away 40 s while the producer wrote 10 records
        a second. Retention deletes whole segments once their newest record is older than
        retention.ms, so by the time the group returned the log started a few hundred
        offsets past its committed position. Everything in between is gone.
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: Held}
        - {id: rejected, label: Rejected}
        - {id: aborted, label: Aborted}
      explanation: >-
        The hypothesis allowed no gap between the log start and the group's committed offset.
        Retention does not look at consumer groups at all: it deletes by age (and by size,
        with retention.bytes), read or not.
    - id: what-consumer-saw
      prompt: The group came back with `auto.offset.reset=earliest`. What did the consumer itself report about the missing records?
      options:
        - {id: nothing, label: "Nothing an application sees: it reset to the log start and read on"}
        - {id: exception, label: "A fatal OFFSET_OUT_OF_RANGE error from poll(), and it stopped"}
        - {id: tombstones, label: "Empty records with null values for the offsets that were deleted"}
        - {id: wait, label: "It waited until the producer wrote the missing offsets again"}
      answer: nothing
      hint: Where does `auto.offset.reset` apply besides a brand-new group?
      explanation: >-
        `auto.offset.reset` applies whenever the committed offset no longer exists, not only
        for new groups. The broker answers OFFSET_OUT_OF_RANGE, the client resets according
        to the setting and logs it, and poll() returns records from the new position. Only a
        comparison of committed offset and log start, or lag alerts, would show the loss.
    - id: latest
      prompt: Had the group used the default `auto.offset.reset=latest` instead, what would it have read when it came back?
      options:
        - {id: newonly, label: "Only records written after it rejoined; the kept backlog skipped too"}
        - {id: same, label: "The same records as with earliest: both start at the log start"}
        - {id: allkept, label: "Every record still kept, oldest first, then the new ones"}
        - {id: error, label: "Nothing at all: latest refuses to reset a group's offsets"}
      answer: newonly
      hint: Compare where earliest and latest point when the committed offset is gone.
      explanation: >-
        latest resets to the log end, so the records still on the topic, between the log start
        and the end, are skipped as well. earliest at least delivers what survived.
    - id: prevent
      prompt: Which change protects a consumer that may be down for up to a day?
      options:
        - {id: longer, label: "Retention well above the longest outage, plus an alert on lag"}
        - {id: commit, label: "Committing more often, so the stored offset is always recent"}
        - {id: earliest, label: "Setting auto.offset.reset to earliest in every consumer"}
        - {id: bytes, label: "Setting retention.bytes to -1 and leaving retention.ms as it is"}
      answer: longer
      hint: Which of these changes how long the broker keeps the records?
      explanation: >-
        Retention is the SLA on how soon consumers must read their data. Size it for the
        longest outage you accept, by time and, if set, by bytes per partition, and alert on
        lag long before the oldest unread record ages out. Committing more often or resetting
        to earliest does not bring deleted records back.
---

A notifications consumer crashes on Friday evening and nobody notices until
Monday morning. When an engineer restarts it, the service starts cleanly,
logs zero errors, and begins emailing customers about Monday's orders. Only
later does support realize that Friday's and Saturday's orders never received
an email.

Kafka did not suffer a bug. The topic was configured to retain records for two
days, and the consumer was offline for three.

### How retention works on disk

Unlike a work queue that holds messages until someone acknowledges them,
Kafka's **retention** deletes old data strictly by **age** or **size** — it
never checks whether any consumer group has finished reading. Two topic configs
control the boundary:

- `retention.ms`: How long records are kept before becoming eligible for
  deletion (default: 7 days; `-1` disables time-based deletion). Think of it as
  an operational SLA on how soon every consumer must read its data.
- `retention.bytes`: Maximum size **per partition** before old data is trimmed
  (default: `-1`, unlimited). Because it is per partition, a 10-partition topic
  with `retention.bytes=1073741824` (1 GiB) can store up to 10 GiB total.

On disk, a partition is not one giant file. Kafka breaks it into sequential
files called **segments**:

```text
time ->         retention.ms window
             |<----------------------->|
 [seg 0-99] [seg 100-119][seg 120-139][active 140-]
  deleted    ^ log start
```

New records are appended to the **active segment**. Once that segment reaches
`segment.bytes` or `segment.ms`, the broker closes ("rolls") it and opens a
new active segment. Retention runs on a background schedule and **only deletes
whole closed segments** — never individual records and never the active
segment. A closed segment is eligible for time-based deletion once its *newest*
record is older than `retention.ms`. Deleting a segment advances the
partition's **log start offset**.

> [!NOTE]
> Because Kafka deletes whole closed segments on a periodic check, `log start`
> moves forward in discrete jumps rather than one offset at a time.

A consumer group's committed offset is just a stored integer. If the broker
advances `log start` past that number while the group is offline, the offset
the group asks for next no longer exists in the log — and `auto.offset.reset`
governs where the consumer resumes.

## What this experiment does

The `lab` service creates a dedicated 1-partition topic configured with
`retention.ms=15000` (15 s) and `segment.ms=2000` (2 s) so segment rolls and
deletions happen within seconds (the brokers run their retention check every
5 s):

```text
 0s       30s   40s               80s        130s    150s
 |-base---|-read|---group offline-|-back-----|-recov-|
           producer writes 10 records/s throughout
```

1. For 10 s, a consumer group reads and commits while a producer writes 10
   records per second.
2. The consumer group goes offline for 40 s while the producer keeps writing.
3. The group reconnects with `auto.offset.reset=earliest` and resumes reading.

The steady-state chart plots **log start minus the group's committed offset**
(updated every second while the group is offline). A value of `0` means the
group's committed offset is still inside the log. Once the group returns, the
metric locks to the gap between what the group last committed and the first
record it actually read upon reconnecting. In Explore,
`orders_trial{trial="retention"}` also exposes `committed`, `log_start`, and
`resumed_at`.

Before starting, work out roughly when the first closed segment becomes
eligible for deletion under `segment.ms=2000` and `retention.ms=15000`, and
compare that with a 40 s outage.

## Try it

Press **Start experiment** and watch the steady-state metric through the fault
window. Once the run completes, answer the questions below.

### What to look for

Compare the metric during the initial 10 s read phase, during the 40 s offline
window, and after the group reconnects. Notice whether any changes happen
smoothly or in segment-sized steps, and read the final flat value after the
group comes back.
