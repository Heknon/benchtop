---
title: Measuring throughput and latency
summary: Predict what raising a consumer's fetch.min.bytes does to end-to-end latency at a low, steady rate, then measure p50 and p99 for three fetch settings.
kind: experiment
stage: options
minutes: 10
concepts: [client-tuning, batching-compression]
assumes: [Linger, batch size and throughput]
sources:
  - target/kafka_2.13-4.3.2/bin/kafka-producer-perf-test.sh
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#FETCH_MIN_BYTES_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#MAX_PARTITION_FETCH_BYTES_CONFIG
experiment:
  hypothesis: Raising the consumer's fetch.min.bytes to 100 KB makes fetches more efficient without pushing end-to-end p99 latency past 100 ms.
  steady_state:
    backend: victoriametrics
    query: 'max(orders_trial{trial="measuring-clients",metric="e2e_p99_ms"})'
    label: end-to-end p99 latency (ms), last 5 s
    threshold: 100
  baseline_s: 20
  inject: {lab: {trial: measuring-clients, rate: 200, phase_s: 30, min_bytes: 100000, short_wait_ms: 50}}
  duration_s: 100
  recovery_s: 20
quiz:
  questions:
    - id: default
      kind: value
      prompt: "With librdkafka's defaults (fetch.min.bytes=1, fetch.wait.max.ms=500), what was the end-to-end p99 latency in milliseconds?"
      window: [30, 48]
      options:
        - {id: low, label: "Under 25 ms", max: 25}
        - {id: mid, label: "25 to 100 ms", min: 25, max: 100}
        - {id: high, label: "100 to 300 ms", min: 100, max: 300}
        - {id: very-high, label: "300 ms or more", min: 300}
      explanation: "With fetch.min.bytes at 1 the broker answers a fetch as soon as one record is there, so a record waits only for the next fetch round trip: about 2 ms at p50 and 12 to 15 ms at p99 here."
      hint: The first plateau of the line, before the setting changes.
    - id: min-bytes
      kind: value
      prompt: "With fetch.min.bytes=100000 and fetch.wait.max.ms=500, what was the p99?"
      window: [62, 78]
      options:
        - {id: low, label: "Under 25 ms", max: 25}
        - {id: mid, label: "25 to 100 ms", min: 25, max: 100}
        - {id: high, label: "100 to 300 ms", min: 100, max: 300}
        - {id: very-high, label: "300 ms or more", min: 300}
      explanation: "200 records/s of about 18 bytes each never add up to 100 KB, so every fetch waited the full 500 ms of fetch.wait.max.ms. A record arriving at a random moment waited 250 ms on average (p50 252 ms) and up to 500 ms (p99 497 ms)."
      hint: The middle plateau.
    - id: short-wait
      kind: value
      prompt: "With fetch.min.bytes=100000 but fetch.wait.max.ms=50, what was the p99?"
      window: [92, 108]
      options:
        - {id: low, label: "Under 25 ms", max: 25}
        - {id: mid, label: "25 to 100 ms", min: 25, max: 100}
        - {id: high, label: "100 to 300 ms", min: 100, max: 300}
        - {id: very-high, label: "300 ms or more", min: 300}
      explanation: "fetch.wait.max.ms caps how long the broker holds a fetch that has not reached fetch.min.bytes. At 50 ms the latency follows the cap: p50 28 ms, p99 56 ms here."
      hint: The last plateau.
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: Held}
        - {id: rejected, label: Rejected}
        - {id: aborted, label: Aborted}
      explanation: "At a low rate, fetch.min.bytes is never reached, so the consumer waits fetch.wait.max.ms on every fetch, and p99 went to about 500 ms. At a high rate the same setting fills quickly and costs little: what it does depends on the traffic."
    - id: tune
      prompt: "A consumer reads 50,000 records/s and spends most of its CPU on fetch requests. Which change makes the biggest difference with the smallest latency cost?"
      options:
        - {id: a, label: "Raise fetch.min.bytes; at that rate the threshold fills in a few milliseconds"}
        - {id: b, label: "Raise fetch.wait.max.ms to 5 s so each fetch waits for more data"}
        - {id: c, label: "Lower max.partition.fetch.bytes so each response is smaller"}
        - {id: d, label: "Add partitions so each fetch request covers fewer of them"}
      answer: a
      explanation: "At 50,000 records/s a 100 KB threshold fills in milliseconds, so each fetch returns more records for little added wait. Raising fetch.wait.max.ms only matters when the threshold is not reached, and then it adds latency. A smaller max.partition.fetch.bytes means more, smaller fetches: the opposite of what helps."
---

The order dashboard's consumer was "tuned for throughput" from a blog post: it now asks
the broker for at least 100 KB per fetch. Its CPU use dropped, and the support team
started asking why new orders take half a second to appear.

## What a fetch waits for

A consumer pulls records with **fetch requests**. The broker answers a fetch when either:

- it has at least `fetch.min.bytes` of new data for the partitions asked for (default 1
  byte), or
- `fetch.wait.max.ms` has passed (500 ms in librdkafka and the Java client).

`max.partition.fetch.bytes` (1 MiB by default) caps how much one partition contributes
to a response; it limits size, never adds wait.

Raising `fetch.min.bytes` means fewer, fuller responses: less work per record for the
broker and the client when data flows fast. When data flows slowly, the threshold is
never met and every fetch waits the full `fetch.wait.max.ms`.

```python
consumer = Consumer(kafkalab.client_config(
    group_id=..., fetch_min_bytes=100000, fetch_wait_max_ms=500))
```

**End-to-end latency** is the time from the producer's `produce()` to the consumer's
`poll()` returning the record. **p50** is the median; **p99** is the value 99% of records
beat, which is what the slowest users see.

## The experiment

The trial writes 200 small orders per second (each carries its send time) to a
3-partition topic, and reads them with a fresh consumer group for 30 s at each setting:

```text
phase 1: fetch.min.bytes=1      fetch.wait.max.ms=500
phase 2: fetch.min.bytes=100000 fetch.wait.max.ms=500
phase 3: fetch.min.bytes=100000 fetch.wait.max.ms=50
```

The line is the p99 over the last 5 seconds of the current phase.
`kafka-producer-perf-test.sh` and `kafka-consumer-perf-test.sh` measure the throughput
side the same way, on your own topics.

## Common traps

- Measuring latency with `consume(500, timeout=0.1)`. It waits for 500 records or the
  timeout, which adds up to 100 ms of its own; a first version of this trial measured a
  52 ms median that way.
- Copying throughput settings to a low-rate consumer. The same setting costs nothing at
  50,000 records/s and 500 ms at 200.
- Reporting averages. A p50 of 2 ms and a p99 of 15 ms are different stories.

## Try it

Before you start, decide where p99 lands for each phase, and whether the hypothesis
survives phase 2.

### What to look for

Three plateaus. In two runs here: default p50 2.0 ms and p99 13.8 to 15.4 ms;
fetch.min.bytes=100000 with a 500 ms wait p50 252 to 253 ms and p99 497 to 498 ms; with a
50 ms wait p50 28 ms and p99 56 ms. The consumer read 200 records/s in every phase:
throughput did not change, only when the records arrived.
