---
title: Scaling out and restoring state
summary: Predict how long a stateful Streams app is silent after it loses the instance that held its store, with and without a standby replica, then measure it.
kind: experiment
stage: failure
minutes: 10
concepts: [streams-scaling]
assumes: [Counting and aggregating]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#NUM_STANDBY_REPLICAS_CONFIG
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#NUM_STREAM_THREADS_CONFIG
experiment:
  hypothesis: A Streams app whose store is backed by a changelog writes output again within 5 seconds of losing the instance that held the store, whatever num.standby.replicas is.
  steady_state:
    backend: victoriametrics
    query: 'max(orders_trial{trial="restoring-state",metric="seconds_to_first_output"})'
    label: seconds to first output after the failover
    threshold: 5
  baseline_s: 20
  inject: {lab: {trial: restoring-state, records: 1000000, restore_bytes_per_s: 2000000, phase2_at_s: 90}}
  duration_s: 200
  recovery_s: 20
quiz:
  questions:
    - id: no-standby
      kind: value
      prompt: With `num.standby.replicas = 0`, how many seconds passed between the failover and the replacement instance's first output?
      window: [80, 150]
      options:
        - {id: instant, label: "Under 5 s", max: 5}
        - {id: short, label: "5 to 10 s", min: 5, max: 10}
        - {id: long, label: "10 to 20 s", min: 10, max: 20}
        - {id: very-long, label: "20 s or more", min: 20}
      explanation: "The replacement started with an empty state directory, so before it could process anything it read the whole changelog: 1,000,000 records, about 24 MB, at the lab's 2 MB/s restore cap took about 12 s. The rebalance and the first record added about 1.5 s."
      hint: The first plateau of the line is the run without a standby.
    - id: standby
      kind: value
      prompt: With `num.standby.replicas = 1`, how many seconds until the first output after the failover?
      window: [185, 215]
      options:
        - {id: instant, label: "Under 1 s", max: 1}
        - {id: short, label: "1 to 6 s", min: 1, max: 6}
        - {id: long, label: "6 to 12 s", min: 6, max: 12}
        - {id: very-long, label: "12 s or more", min: 12}
      explanation: "Instance B already held an up-to-date copy of the store, so it restored 0 records and only waited for the rebalance that moved the task to it: about 4 s."
      hint: The second plateau, near the end of the fault window.
    - id: costs
      prompt: What does `num.standby.replicas = 1` cost while nothing is failing?
      options:
        - {id: a, label: "A second copy of each store on another instance, kept current by reading the changelog"}
        - {id: b, label: "Every input record is processed twice, once by the active task and once by the standby"}
        - {id: c, label: "Each changelog topic gets one more replica on the brokers"}
        - {id: d, label: "Output records are written twice and the consumer has to de-duplicate them"}
      answer: a
      explanation: "A standby task does not process input: it reads the store's changelog and applies it to a local copy, so it costs disk, memory and a changelog consumer on another instance. Broker-side replication of the changelog is set by `replication.factor`, a separate setting."
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: Held}
        - {id: rejected, label: Rejected}
        - {id: aborted, label: Aborted}
      explanation: "Without a standby the app was silent for about 14 s, well past the 5 s threshold. The changelog keeps state safe, but rebuilding a store from it takes time in proportion to its size."
    - id: threads
      prompt: "The app has 6 input partitions and runs on 2 instances with `num.stream.threads = 1`. A third instance is added. What changes?"
      options:
        - {id: a, label: "The 6 tasks are spread over 3 threads; moved tasks restore or warm up their stores first"}
        - {id: b, label: "Nothing until num.stream.threads is raised on the existing instances"}
        - {id: c, label: "Each instance now processes all 6 partitions, a third of the records each"}
        - {id: d, label: "The input topic gets 3 more partitions so the new instance has work"}
      answer: a
      explanation: "Streams makes one task per input partition and spreads tasks over every stream thread in the group, so 6 tasks over 3 threads is 2 each. A task that moves needs its store on the new instance; Kafka 4.3 builds a warm-up copy there first and moves the task once it has caught up. Parallelism is capped by the partition count: a seventh thread would sit idle."
---

The order-totals service runs on two pods. One pod is rescheduled onto a new node with an
empty disk, and the dashboards that read its totals freeze. No error, no lag alert at first:
the app is busy reading its changelog before it processes a single record.

## Tasks, threads and instances

A Streams app splits its work into **tasks**, one per input partition. Each task owns the
stores for its partition. Tasks are spread over every **stream thread** of every instance
that shares the `application.id`; `num.stream.threads` (default 1) sets threads per
instance. Adding instances or threads spreads tasks further, up to one task per thread.

```text
6 partitions -> tasks 0_0 .. 0_5
pod 1 (1 thread): 0_0 0_1 0_2
pod 2 (1 thread): 0_3 0_4 0_5
```

## What a moved task has to do

When a task moves to an instance that has no copy of its store, that instance first
**restores** the store: it reads the store's changelog topic from the beginning and writes
every record into its local RocksDB. Only then does the task process input. Restore time
grows with the changelog's size: seconds for megabytes, many minutes for a store of tens
of gigabytes.

A **standby replica** is a copy of a task's store that another instance keeps current
while the task runs elsewhere, by reading the changelog continuously.
`num.standby.replicas = 1` keeps one per task. When the active instance goes away, the
task moves to the instance with the standby, which has almost nothing left to read.

```java
p.put(StreamsConfig.NUM_STANDBY_REPLICAS_CONFIG, 1);
p.put(StreamsConfig.NUM_STREAM_THREADS_CONFIG, 1);
```

Kafka 4.3 also builds temporary **warm-up** copies on its own: here, an idle second
instance got a caught-up copy even with `num.standby.replicas = 0`. Warm-ups help planned
scale-out, not a replacement instance that starts empty after a loss.

## The experiment

The trial writes 1,000,000 records with distinct keys to a one-partition topic. Instance A
counts them into a store, so its changelog holds about 24 MB. The lab caps B's restore
consumer at 2 MB/s with a broker quota, to stand in for a store hundreds of times larger
on a faster network. Then A leaves the group:

```text
run 1 (no standby): A leaves -> B starts empty -> restore -> output
run 2 (standby):    B runs with a standby -> A leaves -> output
```

The line on the graph is the time from A leaving to B's first output, for the latest run.

## Common traps

- Counting on the changelog alone for availability. It makes state durable, not
  quickly available.
- Adding standbys without the disk for them: each instance then holds its own stores
  plus copies of others'.
- Running more threads than input partitions. Extra threads get no task and sit idle.

## Try it

Before you start, decide how long each run stays silent after the failover, and whether
that breaks a 5 second steady state.

### What to look for

The first plateau (about T+70 s) is the run without a standby; the second (about
T+165 s) is the run with one. Here they came out at 13.98 s and 13.75 s without a standby
(12.2 s of that restoring 1,000,000 records) and 3.79 s and 3.84 s with one (0 records
restored).
