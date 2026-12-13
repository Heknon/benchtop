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

An ad platform bills advertisers per click using campaign totals maintained by a Kafka
Streams app. During a routine node drain, Kubernetes kills the pod mid-stream and
starts a fresh replacement. The replacement catches up cleanly—no errors in the
logs—yet advertisers are overbilled by several percent. Some clicks were counted
twice.

## Why crashes double-count under `at_least_once`

Every stateful Streams task persists three separate things:
1. Updates to the **changelog topic** (backing its RocksDB store),
2. Records written to the **output topic** (`click-counts`),
3. **Committed input offsets** for the `clicks` topic.

Under the default `processing.guarantee = at_least_once`, changelog and output records
are written continuously as events flow through, while input offsets are only committed
periodically every `commit.interval.ms` (30 s by default; 5 s in this lab's starter).
If the process is killed between commits, the changelog is ahead of the committed
offset:

```text
committed offset          SIGKILL
      | clicks 101..140 counted |
      v                         v
------+-------------------------x
restart: store restores to 140, consumer re-reads from 101
         -> clicks 101..140 counted twice (total = 240)!
```

When the replacement starts up, it restores the state store from the changelog (which
already reflects clicks 101–140) and then resumes consuming from the last committed
offset (101). Every click in the uncommitted window gets added a second time.

## Atomic commits with `exactly_once_v2`

Setting `processing.guarantee = exactly_once_v2` wraps all three writes—output
records, changelog records, and input offset commits—inside a single **Kafka
transaction**:

```text
BEGIN TX -> write output + changelog + offsets -> COMMIT
            (crash before COMMIT -> broker ABORTS all 3)
```

Either all three commit together, or none of them do. If the pod is killed mid-batch,
the open transaction is aborted: its uncommitted output and changelog records remain
in the log marked as aborted, and consumers configured with
`isolation.level = read_committed` skip them automatically. On restart, the new
instance restores its store from *committed* changelog records only and resumes from
the matching *committed* input offset—so state and offsets always agree.

```java
p.put(StreamsConfig.PROCESSING_GUARANTEE_CONFIG, StreamsConfig.EXACTLY_ONCE_V2);
```

One line of config, with three operational trade-offs to understand:

- **Faster commit cadence:** `commit.interval.ms` defaults to `100` ms under
  `exactly_once_v2` (down from 30 s) so downstream `read_committed` readers do not
  wait 30 seconds for transactions to become visible.
- **Downstream isolation required:** Any consumer reading `click-counts` must set
  `isolation.level = read_committed`, or it will still read aborted records.
- **Kafka-only boundary:** Kafka transactions cover Kafka topics and state stores
  only. External side effects (like calling an HTTP endpoint or sending an email in
  `peek`) are *not* rolled back on crash.

> [!NOTE]
> Transaction commit markers take up one offset slot each in the log, which is why a
> transactional topic's end offset is slightly higher than the number of data records.

## Common traps

- **Setting `enable.idempotence = true` instead of `exactly_once_v2`.** Producer
  idempotence deduplicates network retries from a single producer session, not records
  re-read after a crash. Your app will still double-count clicks on restart.
- **Just lowering `commit.interval.ms`.** Committing every 100 ms shrinks the crash
  window, so you might get lucky on one run—but a crash still double-counts whatever
  was in flight at that instant.
- **Inspecting `click-counts` with a `read_uncommitted` consumer.** Even when the
  Streams app is running `exactly_once_v2`, a default consumer sees aborted writes and
  makes counts look duplicated.

## Try it

The lab kills your app ~14 seconds in while it is counting 600 clicks (200 per
campaign), then restarts it. The starter uses the default `at_least_once` guarantee.
Switch it to `exactly_once_v2` so the counts stay exact across the crash.

### What to look for

Stdout shows `start 1` reaching `RUNNING`, the kill, and `start 2` returning to
`RUNNING`. The lab checks read `click-counts` with `read_committed`: you should see
exactly 600 committed updates (one per click), all three campaigns ending at `200`,
and transaction commit markers present in the log.

