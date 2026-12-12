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

A notifications consumer was down over a long weekend. When it came back, it
ran without an error and processed Monday's orders. Friday's and Saturday's
orders never got an email. Kafka kept its promise: the topic keeps records for
two days, and the consumer was away for three.

**Retention** removes records by age or size, whether or not anyone has read
them. Two topic configs control it:

- `retention.ms`: how long records are kept. `TopicConfig` calls it "an SLA on
  how soon consumers must read their data". The default is 7 days; `-1` means
  no time limit.
- `retention.bytes`: the maximum size of one partition. Off (`-1`) by default.
  It applies per partition, so the topic can hold that many bytes times its
  partition count.

A partition is stored as a series of **segments**, files that each hold a run
of offsets. The newest, the **active segment**, takes new writes; a segment is
closed when it reaches `segment.bytes` or `segment.ms`. Retention deletes whole
closed segments: one goes when its newest record is older than `retention.ms`.
Deleting a segment moves the partition's **log start offset** forward.

```text
time ->        retention.ms window
            |<----------------------->|
 [seg 0-99][seg 100-119][seg 120-139][active 140-]
  deleted   ^ log start
```

A consumer group's committed offset is just a number stored for the group. If
retention moves the log start past it, the group's next fetch is out of range,
and the consumer falls back to `auto.offset.reset`.

## What this experiment does

The `lab` service runs a trial on its own one-partition topic, with
`retention.ms=15000` and `segment.ms=2000` so that retention acts within
seconds (the brokers check every 5 s):

```text
 0s        30s   40s                 80s        130s    150s
 |-baseline-|read-|---group offline--|-back----- |recovery|
            producer writes 10 records/s throughout
```

1. A group reads for 10 s and commits, while a producer writes 10 records a
   second.
2. The group goes offline for 40 s. The producer keeps writing.
3. The group comes back with `auto.offset.reset=earliest` and reads.

The steady-state line is the log start minus the group's committed offset,
updated every second while the group is offline; 0 means the committed offset
is still in the log. When the group returns, the line is fixed at the number of
offsets between its committed position and the first record it actually read.
`orders_trial{trial="retention"}` in Explore also shows `committed`,
`log_start` and `resumed_at`.

Before you start, work out when the first segment becomes eligible for
deletion, and compare that with 40 s offline.

## Try it

Press **Start experiment** and watch the line during the fault window. When the
run is over, answer the questions.

### What to look for

The line sits at 0 while the group is reading, then climbs in steps as segments
are deleted, then goes flat when the group comes back. The steps are the
segments: retention never deletes part of one.
