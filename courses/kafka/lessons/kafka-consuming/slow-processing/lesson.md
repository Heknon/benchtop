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
      seed: {count: 12, key: "j-{i}", value: '{{"job_id": "j-{i}"}}'}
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

An invoice renderer reads jobs from a topic and takes about a second and a half
per PDF. It consumes ten jobs at a time to be efficient. In production the same
invoices are rendered two, three, four times, the group's members keep
changing, and the log fills with `Application maximum poll interval (6000ms)
exceeded`.

## Two clocks keep a member in its group

A member proves it is alive in two ways:

- **Heartbeats**, sent by a background thread every `heartbeat.interval.ms`. If
  none arrive for `session.timeout.ms` (45 s by default) the coordinator
  removes the member: the process is dead or cut off.
- **Calls to `poll()`/`consume()`**. If your code does not call them for
  `max.poll.interval.ms` (300000 by default), the client itself gives up its
  membership. The doc string: "If poll() is not called before expiration of
  this timeout, then the consumer is considered failed and the group will
  rebalance in order to reassign the partitions to another member."

The second clock catches a process that is alive but stuck. Heartbeats keep
flowing from the background thread, so only the time between polls shows it.

```text
consume(10) ---- 10 jobs x 1.5 s = 15 s ----> commit()
            |<--- 6 s --->|
                          MAXPOLL: leave group
                          partition goes back to the group
                                                commit fails
```

When it leaves, everything it processed since the last successful commit will
be processed again by whoever gets the partition, here the same consumer after
it rejoins. The lab's evidence script saw exactly this: 10 s of processing with
a 6 s limit gave `_MAX_POLL_EXCEEDED` and a commit failing with
`UNKNOWN_MEMBER_ID`. In this lesson's starter the commit fails with
`_ASSIGNMENT_LOST`, and the next `consume()` returns a `_MAX_POLL_EXCEEDED`
error event.

## Make the gap between polls short

The interval is measured between calls, so what matters is how much work you
do per call:

- Take fewer records per call: `consume(1)`, or `poll()`, or a smaller
  `max.poll.records` in the Java client.
- If one record can take longer than the limit, raise `max.poll.interval.ms` to
  more than the worst case, or move the work to a thread and `pause()` the
  partition while it runs (the parallel-processing lesson).

librdkafka refuses to start a consumer whose `max.poll.interval.ms` is below
its `session.timeout.ms`, which is why the starter lowers both to 6 s.

Raising the limit is not free: a member that really is stuck holds its
partitions for that long before anyone notices.

## Common traps

- **Big batches with slow work.** The batch size times the per-record time is
  your poll interval.
- **Catching the failed commit and carrying on.** The work since the last
  commit is redone by another member; the error was the signal.
- **Tuning `session.timeout.ms`.** It governs heartbeats, which a slow but alive
  process keeps sending. It does nothing for this.

## Try it

The starter must keep `max_poll_interval_ms=6000`. Change how it consumes so
that no poll interval is exceeded and each of the 12 jobs is rendered once.

### What to look for

Twelve rows in the sink, no `MAXPOLL` line in the output, and a group history
in the run's panel with a single assignment that never changes. The run takes
about 20 seconds: twelve jobs at 1.5 s each.
