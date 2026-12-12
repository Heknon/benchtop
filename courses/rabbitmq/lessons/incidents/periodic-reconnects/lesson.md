---
title: Channel closed, invoices twice
summary: Billing workers log 'channel closed' every few minutes, and some invoices go out twice.
kind: incident
minutes: 15
concepts: [consumer-timeout, redelivery, at-least-once, key-metrics]
assumes: [Consumer timeouts, Idempotent consumers]
tools: [victoriametrics:dashboards, victoriametrics:explore]
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 40
  - at: {min: 150, max: 420}
    fault: true
    set:
      cluster: {consumer_timeout_ms: 5000}
      billing: {slow_ms: 600}
hints:
- Which side closes the channel, the client or the broker? Look at the node logs.
- A channel closed by the broker with `PRECONDITION_FAILED` names the reason.
- What happens to a channel's unacknowledged messages when it closes?
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the channel closures start? (to the minute)
    tolerance_s: 60
  - id: cause
    prompt: Who closes billing's channels?
    options:
    - {id: broker, label: "The broker: a delivery stayed unacknowledged longer than the consumer timeout"}
    - {id: client, label: The billing client, after an exception in the handler}
    - {id: network, label: The network drops idle connections}
    - {id: heartbeat, label: Missed heartbeats}
    answer: broker
    explanation: "The node logs show `PRECONDITION_FAILED - delivery acknowledgement on channel N timed out`."
  - id: mechanism
    prompt: Why are some invoices sent twice?
    options:
    - {id: redeliver, label: "Closing the channel requeues its unacked messages, including ones billing was still working on; they are delivered again and processed again"}
    - {id: publish, label: The publisher sends duplicates}
    - {id: mirror, label: The mirror delivers a second copy}
    - {id: retry, label: Billing retries every invoice}
    answer: redeliver
    explanation: >-
      With a prefetch of 20 and 600 ms per message, the last message in the
      buffer waits 12 s for its turn. The consumer timeout (lowered to 5 s
      here; 30 minutes by default) is measured from delivery, not from when
      the handler starts. The broker closes the channel, everything unacked
      goes back to the queue, and work already done is done again. Lower the
      prefetch so the buffer drains in time, raise the timeout, and make the
      handler idempotent.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that returns how many duplicate invoices billing processed in the last 5 minutes.
    must_include: [billing]
    expect:
      value: {gt: 1}
    hint: The pipeline counts orders it processed twice.
    placeholder: sum(increase(pipeline_duplicates_total{role="billing"}[5m]))
    explanation: Every one of those is an invoice sent twice.
sources:
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#heartbeat"
- "target/plugins/rabbit-3.13.7/ebin/rabbit_reader.beam"
- "metric:rabbitmq_connections_opened_total"
---

**#billing, 16:40**: *"workers log 'channel closed' every few minutes, and some
invoices are sent twice."*

Customers are receiving duplicate invoices, and the billing team suspects a
flaky network link or a bug in the publisher sending orders twice. Every time
a worker reconnects, the cluster looks mostly healthy again—until the next
closure a few minutes later. To stop the duplicates for good, you need to
know which side is terminating the channel and why.

## How to investigate

Separate network or client crashes from intentional broker closures:

- **Who closed the channel, and what reason did they log?** Inspect the
  RabbitMQ node logs in the console with `rabbitmq-diagnostics log_tail -N 50`
  on each node. When the broker closes a channel, it logs the exact AMQP
  error code and cause.
- **Are whole TCP connections dropping, or only channels?** Compare
  connection churn against channel churn in **Grafana** and the
  **Management UI** (**Connections** and **Channels** tabs) to rule out
  network blips or missed heartbeats.
- **How does a closed channel turn into duplicate invoices?** Check billing's
  processing speed, redelivery rate, and unacknowledged message behavior in
  **Grafana** and **Explore** (MetricsQL) around each closure.

## Your job

1. Press **Start incident**. Observe the clean baseline for a few minutes,
   then watch for the periodic channel closures to begin. The incident runs
   for 15 minutes.
2. Find **when** the closures started, **who** is closing billing's channels,
   and **why** that causes invoices to be sent twice.
3. Prove the duplicate impact with a MetricsQL query in **Explore**.

> [!TIP]
> The node logs are in the console: `rabbitmq-diagnostics log_tail -N 50`
> on each node.
