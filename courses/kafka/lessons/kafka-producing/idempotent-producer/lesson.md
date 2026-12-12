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
  - "librdkafka has one setting for this, and it is off by default (see `docs/evidence`)."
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

A payments producer runs on a congested network. Its requests sometimes time
out, the client retries them, and the ledger downstream finds the same
payment twice. The producer called `produce()` once per payment; the second
copies came from the client itself.

What happens on a timeout:

```text
producer                     broker (leader)
  |-- ProduceRequest [seq 41] -->|  stores 41
  |      (response is late)      |
  | timeout: send it again       |
  |-- ProduceRequest [seq 41] -->|  stores 41 again
```

The client cannot tell "never arrived" from "arrived, answer lost", so it
retries, and the broker has no way to know the batch is a repeat.

An **idempotent producer** fixes that. At start-up it gets a producer id
(PID) and epoch from the cluster, and numbers every batch per partition. The
broker keeps, per partition, the last sequence numbers it stored for each
PID (the *producer state*). A retried batch with a sequence it already has
is acknowledged and not written again; a gap in the sequence is an error.
It also keeps each partition's records in order across retries.

The Java client is idempotent by default since Kafka 3.0. librdkafka, and
with it confluent-kafka, is **not** (`docs/evidence/client_failure_modes.py`
shows the producer state appearing only with the setting on):

```python
producer = Producer(kafkalab.client_config(enable_idempotence=True))
```

It requires `acks=all` and limits in-flight requests to 5 per connection;
librdkafka sets both for you and refuses conflicting values. You can see the
producer state of a partition with
`kafka-transactions.sh describe-producers --topic <t> --partition 0`.

In this lab, `REQUEST_TIMEOUT_MS` is 10, standing in for the congested
network. Leave it as it is.

## Common traps

- **Assuming the Java default.** Code ported from the Java client loses
  idempotence silently on librdkafka.
- **Turning off retries.** `retries=0` reports timed-out records as failed,
  but the broker may have stored them anyway: the topic then holds records
  your program believes were lost.
- **One request in flight.** `max.in.flight.requests.per.connection=1`
  keeps order, but a timed-out request is still sent twice.
- **Expecting end-to-end exactly once.** Idempotence covers one producer
  session and its retries. A process that restarts and re-sends from its own
  input makes new records; that needs keys the consumer can deduplicate on,
  or transactions.

## Try it

Run the starter and look for repeated `seq` values on `payments`. Then make
the broker discard retried copies, without changing the request timeout.

### What to look for

300 records with no repeats, in order per account, and no failed deliveries.
