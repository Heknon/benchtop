---
title: Slower than max.poll.interval.ms
summary: Keep a consumer whose records take seconds each in its group, so every job is processed exactly once.
kind: code
stage: failure
minutes: 10
concepts: [poll-liveness]
assumes: [The poll loop]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#MAX_POLL_INTERVAL_MS_CONFIG
  - docs/evidence/client_failure_modes.py
kafka:
  topics:
    - name: jobs
      partitions: 1
      seed: {count: 12, key: "j-{i}", value: {job_id: "j-{i}"}}
  groups: [renderers]
  watch: [renderers]
runtime:
  timeout: 70
hints:
  - Time one pass of your loop, from one `consume()` call to the next, and compare it with `max_poll_interval_ms`.
  - "When the limit passes, librdkafka logs `MAXPOLL` and leaves the group; the commit that follows fails. Where does the group resume?"
checks:
  - id: no-eviction
    type: output
    title: The consumer never exceeded the maximum poll interval
    stream: all
    not_regex: "maximum poll interval|MAX_POLL_EXCEEDED|UNKNOWN_MEMBER_ID|ASSIGNMENT_LOST|commit failed"
    fail: "The client left the group because too long passed between two polls, and a commit failed after it."
    pass: No poll interval was exceeded and every commit succeeded.
  - id: stable
    type: group
    title: "`renderers` kept its assignment for the whole run"
    group: renderers
    rebalances: 0
  - id: once
    type: sink
    title: Each of the 12 jobs was processed exactly once
    count: 12
    unique: job_id
  - id: clean
    type: exit
    title: The program exits cleanly
---

An invoice renderer pulls jobs from a `jobs` topic and spends about 1.5
seconds generating each PDF. To be "efficient," the developer fetches ten jobs
at a time with `consume(10)`. In production, the same invoices start getting
rendered two, three, and four times, the group's membership churns nonstop, and
the logs fill with `Application maximum poll interval (6000ms) exceeded`.

The pod never crashed, CPU looks fine, and the network is healthy—yet Kafka
keeps kicking it out of the group.

## Two clocks keep a member in its group

Kafka tracks consumer liveness with two separate timers, because a process can
fail in two different ways:

1. **Heartbeats (`session.timeout.ms`, 45 s default)**: A background thread
   inside the client sends heartbeats to the coordinator every
   `heartbeat.interval.ms`. If heartbeats stop arriving for
   `session.timeout.ms`, the coordinator assumes the process crashed or lost
   network connectivity and removes it from the group.
2. **Poll progress (`max.poll.interval.ms`, 5 min default)**: The client also
   measures the wall-clock time between consecutive calls to `poll()` or
   `consume()` on your application thread. If that gap exceeds
   `max.poll.interval.ms`, the client assumes your processing loop is wedged
   (deadlocked, stuck on an external call, or simply chewing through too big a
   batch) and voluntarily leaves the group so another member can take over.

Heartbeats keep flowing from the background thread even if your main loop is
completely frozen. Only the second clock detects a consumer that is alive but
not making progress.

```text
consume(10) --- 10 jobs x 1.5 s = 15 s ---> commit()
            |<-- 6 s -->|
                        MAXPOLL: client leaves group
                        partitions reassigned
                                            commit fails!
```

Once the client exceeds `max.poll.interval.ms`, it leaves the group while your
loop is still halfway through the batch. When the loop finally reaches
`commit()`, the broker rejects it (`_ASSIGNMENT_LOST` or `UNKNOWN_MEMBER_ID`)
because the consumer no longer owns those partitions. On the next `consume()`,
the client surfaces `_MAX_POLL_EXCEEDED`, rejoins the group, and starts reading
again from the last committed offset—re-rendering every invoice from the
uncommitted batch.

## Keep the gap between polls short

Because the timer resets on every call to `poll()` or `consume()`, the gap is
simply **batch size × processing time per record**. You have three levers:

- **Fetch smaller batches.** Taking one record per call (`consume(1)` or
  `poll()`, or lowering `max.poll.records` in Java) drops the inter-poll gap
  from 15 seconds down to 1.5 seconds—well inside a 6-second limit.
- **Raise `max.poll.interval.ms`** if even a single record can legitimately
  take longer than the current limit. Remember the trade-off: a genuinely stuck
  consumer holds its partitions for that entire interval before anyone else can
  take over.
- **Offload slow work to worker threads** and `pause()` the partition while
  still calling `poll()` to keep heartbeats and liveness healthy (covered in
  the parallel-processing lesson).

> [!NOTE]
> librdkafka requires `max.poll.interval.ms` to be greater than or equal to
> `session.timeout.ms`, and refuses to construct a consumer if it is lower.
> That is why lowering `max_poll_interval_ms` to 6 seconds in the starter also
> lowers `session_timeout_ms` to 6 seconds.

## Common traps

- **Big batches paired with slow per-record work.** Fetching 10 or 500 records
  at once feels faster, but if each record makes a slow RPC or renders a PDF,
  the batch multiplies your poll interval and triggers endless rebalance loops.
- **Swallowing a failed commit and continuing.** A commit failure after a long
  batch is the symptom of eviction. Ignoring it does not save the offsets—every
  record since the last good commit will be reprocessed.
- **Raising `session.timeout.ms` to fix `MAXPOLL` errors.** `session.timeout.ms`
  only governs background heartbeats, which a slow but alive process is already
  sending on time. It has no effect on `max.poll.interval.ms`.

## Try it

`jobs` holds 12 invoice-rendering jobs, each taking about 1.5 seconds. The
platform team enforces `max_poll_interval_ms=6000` so a truly stuck pod is
replaced within six seconds—keep that setting unchanged.

Update the starter so the consumer stays within the 6-second poll interval,
never gets evicted from `renderers`, commits cleanly, and renders each of the
12 jobs exactly once.

### What to look for

The sink should contain all 12 jobs with no duplicates, the output should have
no `MAXPOLL`, `MAX_POLL_EXCEEDED`, or `commit failed` lines, and the run panel
should show `renderers` keeping a single stable assignment for the entire run
(roughly 20 seconds total).
