---
title: Retries that reorder
summary: Retry timed-out requests with five in flight, with and without idempotence, and count how often a key's sequence goes backwards on the topic.
kind: experiment
stage: failure
minutes: 10
concepts: [retry-reordering, idempotence]
assumes: [The idempotent producer]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#MAX_IN_FLIGHT_REQUESTS_PER_CONNECTION
tools: [victoriametrics:explore]
experiment:
  hypothesis: With retries on and five requests in flight, a consumer reading one key never sees its sequence numbers go backwards, idempotent producer or not.
  steady_state:
    backend: victoriametrics
    query: 'max(orders_trial{trial="retries-that-reorder",metric="inversions"})'
    label: records whose seq is lower than one already read for the same key
    threshold: 0
  baseline_s: 30
  inject: {lab: {trial: retries-that-reorder, rate: 1000, keys: 10, phase_s: 20, in_flight: 5, request_timeout_ms: 10}}
  duration_s: 70
  recovery_s: 20
quiz:
  questions:
    - id: plain
      kind: value
      prompt: How many times did a key go backwards with the plain (non-idempotent) producer? (The first value the line shows.)
      window: [58, 70]
      unit: " records"
      options:
        - {id: none, label: "None", max: 0.5}
        - {id: few, label: "1 to 100", min: 0.5, max: 100}
        - {id: hundreds, label: "100 to 1000", min: 100, max: 1000}
        - {id: thousands, label: "1000 or more", min: 1000}
      hint: The line jumps once the plain phase has been read back, then drops when the idempotent phase is read.
      explanation: >-
        Each timed-out batch was sent again while the batches behind it had already been
        stored, so its records appear a second time after later ones. Across four runs this
        lab measured between 141 and 2156, out of 15000 records.
    - id: idempotent
      kind: value
      prompt: And with `enable.idempotence=true`? (The line's last value.)
      window: [85, 100]
      unit: " records"
      options:
        - {id: none, label: "None", max: 0.5}
        - {id: few, label: "1 to 100", min: 0.5, max: 100}
        - {id: hundreds, label: "100 to 1000", min: 100, max: 1000}
        - {id: thousands, label: "1000 or more", min: 1000}
      hint: Read the line after its second step.
      explanation: >-
        The idempotent producer numbers each batch. The broker acknowledges a repeat without
        storing it again and refuses a batch whose sequence skips ahead, so the partition
        holds every record once, in the order it was produced.
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: Held}
        - {id: rejected, label: Rejected}
        - {id: aborted, label: Aborted}
      explanation: >-
        Retries with more than one request in flight can put records behind later ones.
        Only the idempotent producer, or a single request in flight, keeps a partition in
        produce order.
    - id: how
      prompt: Batch 40 timed out on the client. How did its records end up after batch 43 on the partition?
      options:
        - {id: inflight, label: "41 to 43 were already sent and stored; 40 was sent again after them"}
        - {id: broker, label: "The broker sorts each partition by arrival time at its network thread"}
        - {id: leader, label: "The partition moved to a new leader, which applied the batches in reverse"}
        - {id: partitioner, label: "The retry went to another partition and was copied back later"}
      answer: inflight
      hint: With five requests in flight, what is already on the wire when the first one times out?
      explanation: >-
        The broker had stored batch 40 but its answer came too late; 41 to 43 left in the
        meantime and were stored. The client cannot tell a late answer from a lost request,
        so it sends 40 again, and the copy lands after 43.
    - id: late-first
      prompt: |
        In Explore, `late_firsts_plain` counts inversions that were a record's *first* copy.
        It stays 0 in this lab: every inversion was a repeat. Which failure would make it
        non-zero?
      options:
        - {id: refused, label: "A retriable error before storing, such as NOT_ENOUGH_REPLICAS, on one batch only"}
        - {id: slow, label: "A slow consumer that reads the partition hours after it was written"}
        - {id: compress, label: "Compressed batches, which the broker unpacks in a different order"}
        - {id: keys, label: "More keys than partitions, so several keys share one partition"}
      answer: refused
      hint: For a first copy to come late, the first attempt must not have been stored at all.
      explanation: >-
        If batch 40 is refused without being written while 41 succeeds, the retry of 40 is
        its only copy and it lands after 41: a true reorder, which the max.in.flight doc
        string warns about. With idempotence the broker refuses 41 as out of sequence until
        40 is in, so the order holds.
---

A producer writes an account's events in order: opened, deposited,
withdrawn. A consumer applies them in the order it reads them. One day the
ledger shows a withdrawal applied before the deposit it depended on, and the
deposit applied twice.

The producer keeps several requests in flight on each connection to hide
network latency: librdkafka allows up to 1000000 by default, the Java client 5.
When a request fails or times out, the client sends its batch again, after
the batches that were behind it have already gone:

```text
send: [40] [41] [42] [43]          40 times out
log:   40   41   42   43   40      40 is sent again
```

If the broker had stored the first 40, the log now holds it twice, and the
second copy comes after 43. If the broker had refused the first 40 (a
retriable error such as `NOT_ENOUGH_REPLICAS`), the only copy of 40 comes
after 43. The doc string of `max.in.flight.requests.per.connection` warns of
exactly this.

Two ways to keep order:

- **One request in flight.** No later batch can overtake a retry; the cost
  is throughput, and timed-out batches are still written twice.
- **The idempotent producer.** Batches carry a producer id and sequence
  number; the broker drops repeats and refuses gaps, with up to 5 in flight.

```python
producer = Producer(kafkalab.client_config(enable_idempotence=True))
```

## What this experiment does

The `lab` service writes 1000 records a second for 10 keys to one partition,
with 5 requests in flight and a 10 ms request timeout, so some requests time
out while the broker is storing them. It runs two phases of 20 s:

```text
 0s       30s          52s            74s       100s    120s
 |baseline-| plain     | idempotent   |reading-->|recovery|
```

After each phase it reads the partition in offset order and counts records
whose `seq` is lower than one already read for the same key. Explore also
shows `duplicates_<phase>`, `late_firsts_<phase>` and `records_<phase>`.

Before you start, predict the count for each phase.

## Common traps

- **Raising max.in.flight for throughput** on a non-idempotent producer.
  Order and throughput are traded against each other there.
- **Trusting `retries` to be harmless.** A retry is a second write unless
  the broker can recognise it.
- **Ordering by offset downstream.** The offset order is the order the
  broker stored records, repeats included, not the order you produced them.

## Try it

Press **Start experiment**. The line jumps when the plain phase has been
read back, and changes again after the idempotent phase.

### What to look for

The size of the first step, the value after the second, and in Explore how
many of the inversions are repeats (`duplicates_plain`) rather than late
first copies.
