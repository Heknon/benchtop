---
title: Linger, batch size and throughput
summary: Run one producer at 1000 records/s with linger.ms 0, 20 and 100, and measure records per request and delivery latency.
kind: experiment
stage: options
minutes: 10
concepts: [batching-compression]
assumes: [Delivery reports, poll and flush]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#LINGER_MS_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#BATCH_SIZE_CONFIG
tools: [victoriametrics:explore]
experiment:
  hypothesis: At a steady 1000 records/s, linger.ms barely changes batching; every produce request carries fewer than 50 records whether linger.ms is 0, 20 or 100.
  steady_state:
    backend: victoriametrics
    query: 'max(orders_trial{trial="linger-and-batching",metric="records_per_request"})'
    label: records per produce request
    threshold: 50
  baseline_s: 30
  inject: {lab: {trial: linger-and-batching, lingers: [0, 20, 100], rate: 1000, phase_s: 20}}
  duration_s: 70
  recovery_s: 20
quiz:
  questions:
    - id: at-twenty
      kind: value
      prompt: How many records did each request carry with `linger.ms=20`? (The middle step of the line.)
      window: [58, 70]
      unit: " records"
      options:
        - {id: few, label: "Under 5", max: 5}
        - {id: ten, label: "5 to 15", min: 5, max: 15}
        - {id: twenty, label: "15 to 40", min: 15, max: 40}
        - {id: many, label: "40 or more", min: 40}
      hint: Multiply the rate by the time a batch is allowed to wait.
      explanation: >-
        The partition's batch opens with the first record and is sent when linger.ms has
        passed (or when it is full). At 1000 records a second, 20 ms collects about 20
        records.
    - id: growth
      kind: ratio
      prompt: How many times more records per request did `linger.ms=100` give than `linger.ms=0`?
      numerator: [78, 90]
      denominator: [38, 50]
      options:
        - {id: same, label: "Under 2 times", max: 2}
        - {id: some, label: "2 to 10 times", min: 2, max: 10}
        - {id: lots, label: "10 to 30 times", min: 10, max: 30}
        - {id: huge, label: "30 times or more", min: 30}
      hint: Compare the last step of the line with the first.
      explanation: >-
        With linger.ms=100 a request carries about 100 records; with 0 it carries a couple.
        Fewer, larger requests mean less per-request overhead on the client, the network and
        the broker, and better compression.
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: Held}
        - {id: rejected, label: Rejected}
        - {id: aborted, label: Aborted}
      explanation: >-
        linger.ms is the main dial for batch size when the producer is not saturated. The
        batch grows until linger.ms passes or batch.size bytes are reached, whichever comes
        first. At 100 bytes a record, 100 ms of records is about 10 KB, far below
        librdkafka's 1 MB default batch.size, so linger.ms alone decided.
    - id: half
      prompt: |
        In Explore, `latency_ms_100` (median time from produce() to the delivery report) came
        out near 55 ms, not 100 ms or more. Why?
      options:
        - {id: wait-varies, label: "Each record waits only the rest of its batch's linger time, about half on average"}
        - {id: ignored, label: "librdkafka ignores linger.ms values above 50 and uses 50 instead"}
        - {id: early, label: "The broker acknowledges a batch before the producer finishes sending it"}
        - {id: clock, label: "The delivery report fires when the batch is created, not when it is stored"}
      answer: wait-varies
      hint: When does the batch's clock start, and when did each record join it?
      explanation: >-
        The linger timer starts with a batch's first record. That record waits the full
        100 ms; the last one waits almost none. Records arrive evenly, so the median waits
        about 50 ms, plus a few milliseconds for the request itself.
    - id: zero-slow
      prompt: |
        Now compare `latency_ms_0` with `latency_ms_20`. In this lab the run with no linger
        had the slower deliveries, often by hundreds of milliseconds. What explains that?
      options:
        - {id: in-flight, label: "Tiny requests hit the in-flight limit, so records queue behind them"}
        - {id: disk, label: "The broker flushes to disk after every request when linger.ms is 0"}
        - {id: retries, label: "linger.ms=0 turns off retries, so failed sends are re-produced later"}
        - {id: warmup, label: "It was the first phase, and the first phase always pays for TLS set-up"}
      answer: in-flight
      hint: Count requests per second at 2 records each, and how long each one holds the connection.
      explanation: >-
        At about 2 records per request the producer needs some 500 requests a second. The
        broker reads the next request on a connection only after it has answered the last
        one (SocketServer mutes the channel meanwhile), and with acks=all each answer waits
        for the followers. Requests queue in the producer and the backlog grows. A little
        linger cuts the request count and with it the delay: the lowest setting is not the
        lowest latency under load.
---

A telemetry service publishes 1,000 small events every second. Sending each
event in its own network request would force the client and broker to process
1,000 separate `ProduceRequest` round trips per second—paying the full fixed
cost of TCP framing, request headers, broker thread scheduling, log appends,
follower replication, and acknowledgements for every single 100-byte record.

Kafka producers avoid that overhead by grouping records destined for the same
partition into **batches** inside a local accumulator before sending them over
the wire.

When the first record for a partition enters an empty accumulator slot, a new
batch opens and its **linger timer** starts. Subsequent records for that same
partition append into that open batch until *whichever happens first*:

- **`linger.ms`** elapses since the batch opened (default: 5 ms in librdkafka
  and in Java clients since Kafka 4.0; 0 ms in older Java clients), or
- **`batch.size`** bytes accumulate in the batch (default: 1 MB in librdkafka;
  16 KB in the Java client).

```text
produce(r1) --> opens batch [r1] & starts linger clock
produce(r2) --> appends     [r1, r2]
produce(r3) --> appends     [r1, r2, r3]
                  |
                  +--> seals & sends when linger.ms expires
                       OR batch.size bytes is reached
```

Once a batch seals, the background I/O thread packs one ready batch per
partition into a `ProduceRequest` and sends it to the partition leader. Even
when `linger.ms=0`, batches can still form naturally whenever the connection is
busy with earlier in-flight requests: records arriving while the connection is
occupied queue up locally and leave together on the next request.

Configuring `linger.ms` in `confluent-kafka` is a single producer option:

```python
from confluent_kafka import Producer
from kafkalab import client_config

producer = Producer(client_config(linger_ms=20))
```

> [!NOTE]
> Batching is always **per partition**. Spreading the same 1,000 records/s
> across 10 partitions gives each partition 100 records/s, so each batch
> collects a tenth as many records during the same `linger.ms` window.

## What this experiment does

The `lab` service runs one producer against a single-partition topic at a
steady 1,000 records/s (100 bytes per record) with `acks=all`. It runs three
20-second phases, each with a fresh producer configured with a different
`linger.ms`:

```text
 0s       30s        52s         72s          92s   120s
 |baseline-| linger 0 | linger 20 | linger 100 |recovery|
```

Every second it publishes two metrics from the client's own statistics:

- **`records_per_request`**: average records carried per produce request
  (librdkafka's `batchcnt`).
- **`latency_ms`**: median time from `produce()` to the delivery report.

At the end of each phase it also records that phase's summary medians as
`records_per_request_<linger>` and `latency_ms_<linger>`.

Before starting, predict how many records per request each phase will carry,
and predict how delivery latency will compare across the three phases.

## Common traps

- **Assuming identical defaults across clients.** Both clients accept
  `linger.ms` and `batch.size`, but librdkafka defaults `batch.size` to 1 MB
  whereas the Java client defaults it to 16 KB. Copying a config between
  languages without checking both settings can change batching dramatically.
- **Tuning on an idle topic.** At 10 records/s, raising `linger.ms` from 5 ms
  to 20 ms collects almost no extra records. Always measure batching and
  latency at your real production traffic rate.
- **Ignoring partition count.** Adding partitions splits traffic across more
  independent batches, shrinking each batch unless total throughput grows or
  `linger.ms` increases.

## Try it

Press **Start experiment**. The chart plots `records_per_request` across the
three phases. Open Explore and query
`orders_trial{trial="linger-and-batching"}` to inspect `latency_ms` alongside
it.

### What to look for

How `records_per_request` steps across the three `linger.ms` settings, how
`latency_ms` moves in each phase, and whether `latency_ms` matches your
initial intuition for both `linger.ms=0` and `linger.ms=100`.
