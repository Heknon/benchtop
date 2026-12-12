---
title: Offsets that no longer exist
summary: What a consumer does when its committed offset has been deleted by retention, and what each auto.offset.reset value costs you.
kind: quiz
stage: failure
minutes: 5
concepts: [retention, auto-offset-reset]
assumes: [Where a new group starts]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/protocol/Errors.java
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#RETENTION_MS_CONFIG
quiz:
  questions:
    - id: deleted
      prompt: |
        A reporting consumer was switched off for a week. Its group committed offset 5 on
        partition 0. The topic keeps data for three days, and partition 0 now runs from
        offset 56 to 65. What does the broker answer when the consumer fetches from
        offset 5?
      options:
        - {id: oor, label: "`OFFSET_OUT_OF_RANGE`: offset 5 is outside what the partition holds"}
        - {id: start, label: "The records from offset 56 on, with no error, since 56 is the next offset"}
        - {id: empty, label: "An empty response, until a record with offset 5 is written again"}
        - {id: unknown, label: "`UNKNOWN_TOPIC_OR_PARTITION`, since that part of the log is gone"}
      answer: oor
      explanation: "A fetch below the log start (or above the log end) is refused with `OFFSET_OUT_OF_RANGE`, \"The requested offset is not within the range of offsets maintained by the server\". The client never sees it as an error in a default setup, because `auto.offset.reset` handles it first."
    - id: earliest
      prompt: |
        Same consumer, with `auto.offset.reset=earliest`. It starts again. What happens?
      options:
        - {id: resume56, label: "It reads from offset 56 with no error; offsets 5 to 55 are skipped without a word"}
        - {id: fails, label: "It stops with an error, because the committed offset is invalid"}
        - {id: from0, label: "It reads from offset 0 of the topic, re-reading every record"}
        - {id: waits, label: "It waits for an operator to reset the group with the CLI"}
      answer: resume56
      explanation: "`auto.offset.reset` also applies when the committed offset \"does not exist any more on the server\". earliest moves the position to the log start, 56. In this lab's run the consumer's first record was offset 56 and it reported no error. Fifty-one records were deleted before anyone read them; earliest only means \"as early as still exists\"."
    - id: latest
      prompt: |
        A second group in the same state uses the default, `auto.offset.reset=latest`. What
        does it read when it starts?
      options:
        - {id: none, label: "Nothing that is already there: it jumps to offset 65 and waits for new records"}
        - {id: from56, label: "Offsets 56 to 64, since those are the latest records on the partition"}
        - {id: error, label: "An `OFFSET_OUT_OF_RANGE` error from `poll()`"}
        - {id: from5, label: "Everything from offset 5, since a committed offset always wins"}
      answer: none
      explanation: "latest moves the position to the end. On this lab it read 0 records; the nine still on the partition were skipped along with the 51 deleted ones. A consumer that is down longer than retention silently loses everything, whichever of the two you pick; latest just loses more."
    - id: error
      prompt: |
        You would rather be told. Which setting makes a librdkafka consumer report the
        problem instead of moving on?
      options:
        - {id: err, label: "`auto.offset.reset=error`: `poll()` returns an `_AUTO_OFFSET_RESET` error event"}
        - {id: nocommit, label: "`enable.auto.commit=false`: the consumer refuses to move without a commit"}
        - {id: retention, label: "`retention.ms=-1` on the consumer, so it ignores the topic's retention"}
        - {id: eof, label: "`enable.partition.eof=true`: an end-of-partition event marks the gap"}
      answer: err
      explanation: "librdkafka accepts `error` (the Java client calls it `none`). In this lab's run the consumer got `_AUTO_OFFSET_RESET: fetch failed due to requested offset not available on the broker: Broker: Offset out of range` and read nothing. Your code then decides: alert, reset to a time with `offsets_for_times`, or start from earliest on purpose. `retention.ms` is a topic setting, not a consumer one."
    - id: prevent
      prompt: Which of these actually prevents the loss for a consumer that may be down for a week?
      options:
        - {id: retain, label: "Topic retention longer than the longest outage you accept, with lag alerts well before it"}
        - {id: earliest, label: "Setting `auto.offset.reset=earliest` on every consumer"}
        - {id: commitmore, label: "Committing offsets more often, so the committed offset stays recent"}
        - {id: group, label: "Keeping a member of the group running, even if it processes nothing"}
      answer: retain
      explanation: "Retention deletes data whether or not anyone has read it; `retention.ms` \"represents an SLA on how soon consumers must read their data\". Commits only record a position, and an idle member does not stop deletion. The only defences are retention sized for your outages and alerting on lag (or on time behind) long before the data expires."
---

A consumer's committed offset is a promise from the group: "next time, start
here". Retention makes no such promise. A topic with `retention.ms` of three
days deletes segments older than that whether or not any group has read them,
and the log start offset moves up.

```text
committed: 5
partition 0 today:          [56][57] ... [64] | 65
deleted by retention: 0..55 ^ log start          ^ log end
```

When the consumer comes back and asks for offset 5, something has to give.
What the broker answers, and what the client does with the answer, is what
these questions are about.

The questions below come from a run on this lab: a topic with a three-second
retention, three groups that had committed offset 5, and enough new records
for the old segments to expire. By the time the groups came back, partition 0
held offsets 56 to 64.

## Words used here

- **Log start offset**: the first offset a partition still holds. Retention
  and deletions move it forward; it never moves back.
- **`retention.ms`**: a topic setting. Whole segments older than this are
  deleted. The doc string calls it "an SLA on how soon consumers must read
  their data".
