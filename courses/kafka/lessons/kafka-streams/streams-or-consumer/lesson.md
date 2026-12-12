---
title: Streams, a plain consumer, or something else?
summary: Four jobs from the order platform, and for each, whether Kafka Streams, a plain consumer, or another tool fits best.
kind: quiz
stage: judgment
minutes: 6
concepts: [streams-basics, ktable-state]
assumes: [Your first topology]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/KStream.java
quiz:
  questions:
    - id: email
      prompt: "Each `paid` event on `order-updates` must send the customer a receipt email through a mail API that is slow and sometimes down. What fits?"
      options:
        - {id: a, label: "A plain consumer that commits after each email succeeds and retries with backoff"}
        - {id: b, label: "A Streams app that calls the mail API inside foreach(), with exactly_once_v2 on"}
        - {id: c, label: "A Streams app that writes emails to a topic and a KTable of sent receipts"}
        - {id: d, label: "A Connect sink connector reading order-updates with the default settings"}
      answer: a
      explanation: "The work is one side effect per record, with no state and no output topic. A plain consumer controls exactly when it commits and how it retries a slow API. Streams' exactly-once covers what it writes to Kafka, not an email sent from `foreach()`, and a blocked call inside a stream thread stalls every task on that thread."
      hint: Is there any state to keep, or any Kafka output to produce?
    - id: revenue
      prompt: "Finance wants revenue per tenant per hour, updated live, on a topic that a dashboard reads. Late orders arrive up to 10 minutes late. What fits?"
      options:
        - {id: a, label: "A Streams app with a windowed aggregate, a grace period and a changelog-backed store"}
        - {id: b, label: "A plain consumer that keeps totals in a HashMap and writes them every minute"}
        - {id: c, label: "A plain consumer that writes each order to Postgres and a cron job that sums the rows"}
        - {id: d, label: "kafka-console-consumer piped into a script that sums each hour's output"}
      answer: a
      explanation: "This is what Streams is for: keyed state, event-time windows, late records within a grace period, and a store that survives restarts through its changelog. A HashMap in a plain consumer loses its totals on every restart and has no idea of event time. Postgres plus cron works, but is a second system and is not live."
    - id: copy
      prompt: "Every record on `orders` must also land in an S3 bucket for the data lake, unchanged, in hourly files. What fits?"
      options:
        - {id: a, label: "A Kafka Connect S3 sink connector configured for the topic and the bucket"}
        - {id: b, label: "A Streams app with a foreach() that uploads each record to S3"}
        - {id: c, label: "A plain consumer that buffers records and uploads a file every hour"}
        - {id: d, label: "A Streams app that writes to a topic named after the bucket"}
      answer: a
      explanation: "Copying a topic to an external system unchanged is Connect's job: the S3 sink handles batching into files, offsets, retries and restarts, with no code to maintain. A hand-written consumer can do it, but you would rewrite what the connector already does. Streams adds nothing when there is no transformation and no state."
    - id: lookup
      prompt: "The checkout service needs each customer's current tier, from the compacted `customers` topic, to price each order as it is placed. Orders come in over HTTP, not from Kafka. What fits?"
      options:
        - {id: a, label: "Materialize customers as a store in a Streams app and query it from the service"}
        - {id: b, label: "A KStream-KTable join between the HTTP requests and the customers table"}
        - {id: c, label: "Read the whole customers topic from the beginning on every HTTP request"}
        - {id: d, label: "A plain consumer with a fresh group id per request that seeks to the customer's key"}
      answer: a
      explanation: "A KTable (or GlobalKTable) built from `customers` keeps one current tier per customer in a local store, and an interactive query reads it in microseconds. A join needs both sides to be Kafka streams; HTTP requests are not. Reading the topic per request is slow and puts load on the brokers, and Kafka has no lookup by key."
---

Kafka Streams is a library for programs that read topics, keep state, and write topics.
Not every job that reads Kafka needs it, and using it where it does not fit adds internal
topics, state directories and rebalances for nothing.

Three questions sort most jobs:

- Does the job keep state across records (counts, joins, windows, the latest value per
  key)? Streams keeps that state in stores backed by changelog topics.
- Does it write its results to Kafka? Streams' exactly-once covers Kafka output only; a
  side effect in another system needs your own retries and idempotency.
- Is it a plain copy between Kafka and another system? Kafka Connect does that with
  configuration instead of code.

A job with no state that calls another system once per record is a plain consumer's job.
Pick the tool for each job below.
