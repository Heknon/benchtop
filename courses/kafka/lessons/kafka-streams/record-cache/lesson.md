---
title: Why you see fewer updates
summary: Predict how many output records a Streams count emits for 2,000 inputs, with the record cache on and off, then measure it.
kind: experiment
stage: failure
minutes: 8
concepts: [ktable-state]
assumes: [Counting and aggregating]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#STATESTORE_CACHE_MAX_BYTES_CONFIG
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#COMMIT_INTERVAL_MS_CONFIG
experiment:
  hypothesis: A Kafka Streams count writes one output record for every input record, whatever the record cache size.
  steady_state:
    backend: victoriametrics
    query: 'max(orders_trial{trial="record-cache",metric="outputs_per_100_inputs"})'
    label: output records per 100 inputs
    threshold: 90
    direction: below
  baseline_s: 30
  inject: {lab: {trial: record-cache, inputs: 2000, keys: 50, run_s: 20, phase2_at_s: 60}}
  duration_s: 140
  recovery_s: 20
quiz:
  questions:
    - id: cached
      kind: value
      prompt: With the default record cache (10 MiB), how many output records did the count write per 100 input records?
      window: [70, 100]
      options:
        - {id: few, label: "Fewer than 10", max: 10}
        - {id: some, label: "10 to 50", min: 10, max: 50}
        - {id: most, label: "50 to 90", min: 50, max: 90}
        - {id: all, label: "90 or more", min: 90}
      explanation: "The cache holds the latest count per key and forwards it when the app commits or the cache needs room. 2,000 inputs over 50 keys, processed within one commit, leave 50 counts to forward: one per key."
      hint: The first plateau of the line, after the first run finishes, is the cached run.
    - id: uncached
      kind: value
      prompt: With `statestore.cache.max.bytes` set to 0, how many output records per 100 inputs?
      window: [140, 165]
      options:
        - {id: few, label: "Fewer than 10", max: 10}
        - {id: some, label: "10 to 50", min: 10, max: 50}
        - {id: most, label: "50 to 90", min: 50, max: 90}
        - {id: all, label: "90 or more", min: 90}
      explanation: "With no cache, every update to the store is forwarded at once: each input changes one count, and each change is an output record and a changelog write."
      hint: The second plateau, near the end of the fault window.
    - id: decides
      prompt: With the cache on, what decides how many output records a key produces?
      options:
        - {id: a, label: "How many commits (or cache evictions) happened while that key was being updated"}
        - {id: b, label: "How many input partitions the key's records were spread over"}
        - {id: c, label: "How many input records arrived for the key within one poll() batch"}
        - {id: d, label: "The producer's linger.ms and batch.size for the output topic"}
      answer: a
      explanation: "Updates to one key in the cache replace each other; the latest is forwarded when the task commits (every `commit.interval.ms`, 30 s by default with at_least_once) or when the cache is full and evicts it. A key updated across three commits emits about three records. The producer's batching groups records into requests but never drops one."
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: Held}
        - {id: rejected, label: Rejected}
        - {id: aborted, label: Aborted}
      explanation: "The cached run fell far below one output per input, which breaks the steady state. Neither run lost information: the last record per key is the same final count either way."
    - id: test
      prompt: "A test reads the output topic of a live app and asserts it saw the counts 1, 2, 3 for a key that received three records in a second. It passes on a laptop and fails in CI. What should the test do instead?"
      options:
        - {id: a, label: "Assert on the last value per key, or use TopologyTestDriver where every update is visible"}
        - {id: b, label: "Raise commit.interval.ms so the app commits less often while the test runs"}
        - {id: c, label: "Read the output with isolation.level=read_committed so no update is skipped"}
        - {id: d, label: "Retry the assertion until all three updates have arrived on the topic"}
      answer: a
      explanation: "Which intermediate updates appear depends on commit timing and cache size, so a test that wants them is flaky by design. The final value per key is deterministic. TopologyTestDriver forwards each update (its tests do not depend on cache flushes), and setting the cache to 0 in a test config also makes every update visible. Raising the interval hides even more updates, and nothing a reader does brings back records that were never written."
---

Your count from the previous lesson wrote far fewer records to its output topic than it
read. Someone reviewing it asks whether it dropped data. It did not: Kafka Streams
puts a cache in front of every state store, and the cache decides when an update goes
downstream.

## The record cache

Each aggregation's store has a **record cache** in memory. When a record updates a
key, the new value goes into the cache and replaces any value already there for that
key. Nothing is forwarded yet. The cache flushes, sending the latest value of each
dirty key to the output topic and the changelog, when:

- the task **commits**, every `commit.interval.ms`: 30,000 ms by default with
  `processing.guarantee=at_least_once`, 100 ms with `exactly_once_v2`;
- the cache is full and has to evict entries to make room.

`statestore.cache.max.bytes` sizes the cache for all threads of the instance; its
default is 10 MiB (`10 * 1024 * 1024L` in `StreamsConfig`), and 0 turns it off.

```text
input: a a b a b a ...  cache: a=4, b=2
                        (replaced in place)
                              | commit
                              v
                        output: a=4, b=2
```

The trade-off: fewer writes to the output topic and the changelog, against less
visibility of intermediate values and up to one commit interval of delay.

## What this experiment runs

The lab's `record-cache` trial writes 2,000 records over 50 keys (`customer-0` to
`customer-49`) to a three-partition topic. It then runs a Java Streams app that counts
records per key, twice, each for 20 seconds with `commit.interval.ms` at its default:

1. with `statestore.cache.max.bytes` at its default;
2. 60 seconds after the start of the fault window, again with it set to 0.

After each run it counts the records on that run's output topic and publishes output
records per 100 inputs, the line on the chart.

```text
 0s        30s            ~60s             ~120s        170s   190s
 |-baseline-|- run 1 ... -|-- run 2 ... ---|------------|-recov-|
```

Before you start, decide what each run should write.
