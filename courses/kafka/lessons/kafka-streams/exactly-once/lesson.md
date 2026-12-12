---
title: Exactly-once in Streams
summary: Make a click-counting app that is killed in the middle of its work come back with every count exact.
kind: code
stage: failure
minutes: 9
concepts: [streams-eos]
assumes: [Counting and aggregating]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#PROCESSING_GUARANTEE_CONFIG
kafka:
  topics:
    - name: clicks
      partitions: 3
      seed:
        count: 600
        key: "{['camp-a', 'camp-b', 'camp-c'][i % 3]}"
        value: {click_id: "k-{i}", campaign: "{['camp-a', 'camp-b', 'camp-c'][i % 3]}"}
    - {name: click-counts, partitions: 3}
runtime:
  language: java
  timeout: 100
  crash: {after_s: 14}
hints:
  - The lab kills the app about 14 seconds in and starts it again. Which clicks does the second start read, and what count does it start from?
  - The count in the store and the offsets of the clicks are saved at different moments. What would have to happen for them to be saved together?
  - Look at the processing guarantees `StreamsConfig` offers.
checks:
  - id: no-overcount
    type: records
    title: "No committed count on `click-counts` goes past 200"
    topic: click-counts
    isolation: read_committed
    where: {value: {gt: 200}}
    count: 0
    pass: "No committed count goes past 200."
  - id: one-update-per-click
    type: records
    title: "`click-counts` has exactly one committed update per click"
    topic: click-counts
    isolation: read_committed
    count: 600
    pass: "600 committed updates for 600 clicks."
  - id: all-counted
    type: records
    title: "Each campaign's count reaches 200"
    topic: click-counts
    isolation: read_committed
    where: {value: 200}
    count: 3
    fail: "Not every campaign reached 200 committed clicks. Did the second start finish the work in time?"
    pass: "All three campaigns reach 200."
  - id: transactional
    type: offsets
    title: "`click-counts` is written in transactions"
    topic: click-counts
    end: {gt: 600}
    fail: "That is no more than its updates, so no transaction markers were written: the counts were not produced in transactions, and only the crash's timing kept them exact."
    pass: "Commit markers sit between the updates: the counts were written in transactions."
  - id: restarted
    type: output
    title: The app was killed and came back to RUNNING
    regex: "start 2: \\w+ -> RUNNING"
    fail: "The second start never reached RUNNING."
    pass: "The second start reached RUNNING."
---

An ad platform bills advertisers per click, from the counts a Streams app keeps per
campaign. The pod running it is killed, Kubernetes starts it again, it catches up, and
the invoices come out a few percent high. Nothing logged an error: the app counted some
clicks twice.

## Why a restart counts twice

A Streams task saves three things, at different moments:

```text
click read --> store updated --> changelog record
           \--> output record
every commit.interval.ms: input offsets committed
```

With the default guarantee, **at-least-once**, the store's changes and the output go
to Kafka as they happen, and the input offsets are committed every
`commit.interval.ms` (30 s by default; this lab's app uses 5 s). Kill the app between two
commits and the second start rebuilds the store from the changelog, which already
holds the new counts, then reads again from the last committed offset. Every click
since that commit is added a second time.

```text
committed offset           kill
      |  clicks 101..140 counted |
      v                          v
------+--------------------------x
restart: store says 140, reading starts at 101 again
         -> counts go up to 240 for 200 clicks
```

## Saving everything in one transaction

**Exactly-once** (`processing.guarantee = exactly_once_v2`) puts the changelog writes,
the output records and the input offsets of each commit into one Kafka transaction.
Either all of it is committed or none of it is. After a kill, the open transaction is
aborted: its changelog records and output records stay in the log but are marked
aborted, and readers with `isolation.level = read_committed` skip them. The second start
restores the store from committed changelog records only and reads from the committed
offset, so the two agree.

```java
p.put(StreamsConfig.PROCESSING_GUARANTEE_CONFIG, StreamsConfig.EXACTLY_ONCE_V2);
```

One line, with costs: each commit is a transaction, so the commit interval drops to
100 ms by default, and output becomes visible to `read_committed` consumers only when
its transaction commits. Downstream consumers must use `read_committed`, or they see
the aborted records too. The guarantee covers what the app writes to Kafka; an email
sent from inside `peek` is still sent twice.

## Common traps

- Turning on `enable.idempotence` for the producer. It removes duplicates caused by
  producer retries, not by reprocessing; in this lab that variant still wrote 644
  committed updates for 600 clicks.
- Lowering `commit.interval.ms` instead. It shrinks the window of clicks that are
  counted twice; it does not close it. A 100 ms interval came out exact in one run
  here, and the next kill can land at a worse moment.
- Reading the output with a plain consumer. It sees aborted records, so the counts
  look duplicated even when the app is exactly-once.

## Try it

The lab kills the app about 14 seconds in, while it is counting the 600 clicks (200 per
campaign), and starts it again. The starter uses the default guarantee. Make the counts
exact across the crash.

### What to look for

The run output shows `start 1` reaching RUNNING, the kill, then `start 2` going to
RUNNING again. The checks read `click-counts` with `read_committed`: exactly 600
updates, one per click, and no count above 200. With the starter, one run here saw 654
updates and 56 counts above 200.
