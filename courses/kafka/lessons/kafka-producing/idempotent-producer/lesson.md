---
title: The idempotent producer
summary: Stop a payments producer from writing duplicates when its requests time out and it retries.
kind: code
stage: failure
minutes: 8
concepts: [idempotence]
assumes: [Delivery reports, poll and flush]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#ENABLE_IDEMPOTENCE_CONFIG
  - target/kafka_2.13-4.3.2/bin/kafka-transactions.sh
  - docs/evidence/client_failure_modes.py
kafka:
  topics:
    - {name: payments, partitions: 1}
  env: {REQUEST_TIMEOUT_MS: "10"}
runtime:
  timeout: 90
hints:
  - Open the topic in the run's panel and find two records with the same `seq`. Did the program ever produce that `seq` twice?
  - A request that times out on the client may still have been stored by the broker. What would the broker need to know to recognise the second copy?
  - "librdkafka has one setting for this, and it is off by default."
checks:
  - id: once
    type: records
    title: "Each payment is on `payments` once"
    topic: payments
    unique: seq
    pass: "`payments` holds 300 records and no `seq` twice, although requests timed out and were retried."
  - id: all
    type: records
    title: Every payment is there
    topic: payments
    sequence: seq
    from: 0
    to: 299
    pass: "Every `seq` from 0 to 299 is on `payments`."
  - id: in-order
    type: records
    title: Each account's payments are in order
    topic: payments
    ordered_by: seq
    pass: "For each of the 7 accounts, `seq` only goes up along the partition."
  - id: clean
    type: exit
    title: No delivery was reported as failed
    pass: The producer exited 0 with every delivery confirmed.
    hint: A record reported as failed may still be on the topic; the producer must not give up on it.
---

A payments service publishes to Kafka across a congested network. Now and then
a request times out, the producer retries automatically, and the downstream
ledger sees the exact same payment twice. The application only called
`produce()` once per payment—the duplicate was created by the producer client's
own retry loop.

Why does a retry create a duplicate? Because from the client's perspective,
"the request never reached the broker" and "the broker wrote the batch, but
its acknowledgement arrived too late" look identical:

```text
producer                       broker (leader)
  |-- ProduceRequest [seq 41] -->|  appends 41 to log
  |    (ack delayed / lost)      |
  | timeout -> retry!            |
  |-- ProduceRequest [seq 41] -->|  appends 41 AGAIN!
```

Without extra metadata, the broker has no way to tell that the second request
is a repeat of the first, so it appends the batch a second time.

An **idempotent producer** solves this by making retries recognizable to the
broker:

1. **Producer ID (PID) and epoch:** at startup, the producer requests a unique
   PID and epoch from the cluster.
2. **Per-partition sequence numbers:** the producer stamps every batch for a
   partition with a monotonically increasing sequence number (`0, 1, 2, ...`).
3. **Broker-side deduplication:** each partition leader tracks the most recent
   sequence numbers committed for each PID (its *producer state*).

When a retried batch arrives with a sequence number the broker already
committed, the broker **acknowledges it without writing a second copy**. And
if a batch arrives with a sequence number that skips ahead (a gap), the broker
rejects it until the earlier batch lands—preserving strict per-partition order
even when multiple requests are in flight.

```text
producer (PID=7)               broker (tracks PID=7: last=41)
  |-- [PID=7, seq=41] --------->|  already stored!
  |<-------- ACK (no-op) -------|  discards duplicate
```

There is one major trap between clients: the Java Kafka producer enables
idempotence **by default** (since Kafka 3.0), whereas librdkafka—and therefore
`confluent-kafka`—leaves it **off by default**. Turn it on explicitly:

```python
producer = Producer(kafkalab.client_config(enable_idempotence=True))
```

Idempotence requires `acks=all` and at most `5` in-flight requests per
connection; librdkafka configures both automatically and rejects conflicting
settings. You can inspect a partition's tracked PIDs and sequence numbers with
`kafka-transactions.sh describe-producers --topic <t> --partition 0`.

In this lab, `REQUEST_TIMEOUT_MS` is set to `10` to simulate a congested
network that forces frequent retries. Leave it unchanged.

> [!WARNING]
> Idempotence protects **one running producer session** against network
> retries. If the process crashes, restarts, and re-reads the same upstream
> input, the new process receives a fresh PID—so those re-sent records are
> brand-new to Kafka. Preventing cross-restart duplicates requires consumer
> deduplication keys or Kafka transactions.

## Common traps

- **Assuming Java defaults in Python.** Code ported from Java silently loses
  idempotence on `confluent-kafka` unless `enable_idempotence=True` is set.
- **Disabling retries (`retries=0`) to avoid duplicates.** Turning off retries
  does not prevent ambiguous timeouts: the broker may have stored the batch
  before the timeout fired, leaving records on the topic that your application
  believes failed.
- **Setting `max.in.flight.requests.per.connection=1` instead.** One request
  in flight preserves order, but a timed-out batch whose ack was lost is still
  retried and written twice.
- **Expecting idempotence to deduplicate application bugs.** Calling
  `produce()` twice for the same payment assigns two different sequence
  numbers; the broker happily stores both.

## Try it

Run the starter first and inspect `payments` in the run's panel to see
repeated `seq` values. Then enable idempotence on the producer without changing
`REQUEST_TIMEOUT_MS`, so the broker discards every retried copy.

### What to look for

Exactly 300 records on `payments` (`seq` 0 to 299) with zero duplicates, every
account's events in strictly increasing `seq` order, and exit code `0` with
zero failed deliveries.
