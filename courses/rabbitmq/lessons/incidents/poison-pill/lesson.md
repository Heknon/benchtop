---
title: Billing is busy doing nothing
summary: Billing workers are at full speed, but the billing queue keeps growing.
kind: incident
minutes: 15
concepts: [poison-messages, redelivery, key-metrics]
assumes: [Poison messages, The metrics that matter]
tools: [victoriametrics:dashboards, victoriametrics:explore]
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 40
  - at: {min: 150, max: 420}
    fault: true
    set:
      billing: {poison_every: 40, on_error: requeue}
hints:
- Billing's workers are busy. Busy doing what? Compare deliveries with acks.
- Look at the redelivery rate on the cluster, then per queue.
- A message that fails and is requeued goes straight back to the head of the queue.
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the problem start? (to the minute)
    tolerance_s: 60
    hint: Find where the redelivery rate leaves zero.
  - id: cause
    prompt: Which queue is the problem in?
    options:
    - {id: billing, label: "`billing`"}
    - {id: shipping, label: "`shipping`"}
    - {id: orders, label: "the `orders` exchange"}
    - {id: dead, label: "`orders.dead`"}
    answer: billing
    explanation: Only billing's consumers fail and requeue. The other queues drain normally.
  - id: mechanism
    prompt: What is happening?
    options:
    - {id: poison, label: Some messages always fail; the consumer requeues them, so they come straight back and loop forever}
    - {id: slow, label: The billing consumers got slower}
    - {id: broker, label: RabbitMQ stopped delivering to billing}
    - {id: lost, label: Billing's acks are being lost by the broker}
    answer: poison
    explanation: >-
      Every 40th order can never be processed. The consumer `nack`s it with
      `requeue=true`, the broker puts it back at the head of the queue and
      delivers it again at once. The loop burns the consumers' time, and the
      number of looping messages only grows. Fix it by dead-lettering
      (`requeue=false` with a DLX) or by counting attempts and parking the
      message.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that returns the cluster's redelivery rate, in messages per second, right now.
    must_include: [redeliver]
    expect:
      value: {gt: 5}
    hint: The redelivered counter is per channel, aggregated per node. Sum its rate across nodes.
    placeholder: sum(rate(rabbitmq_..._redelivered_total[2m]))
    explanation: Redeliveries were zero before the fault and now outnumber new orders. That's the loop.
    must_match:
    - pattern: \b(rate|increase|irate)\s*\(
      message: The counter is a running total since each node started; take its `rate()` over a short window.
    mistakes:
    - pattern: pipeline_
      message: That's the application's own counter. Show it from the broker's side, which you'd have even if the app had no metrics.
sources:
- "metric:rabbitmq_global_messages_redelivered_total"
- "target/plugins/rabbit-3.13.7/ebin/rabbit_dead_letter.beam"
- course/evidence/redelivered_after_recovery.out
---

**#billing-oncall, 10:42**: *"billing workers are at 100% CPU but the queue
isn't going down. Did RabbitMQ stop delivering?"*

Customers are waiting on invoices, and the billing queue depth is climbing
steadily. The on-call engineer sees maxed-out worker CPU alongside a growing
backlog and assumes the broker stalled—a classic misleading first symptom.
When workers are pegged yet making no headway, the real question isn't
whether they're busy; it's what they're spending that CPU on.

## How to investigate

Before jumping to a restart or scaling workers, test three competing
hypotheses:

- **Did the broker stop delivering?** Check the per-queue *deliver* rate in
  the **Management UI** and on the **Grafana** RabbitMQ dashboard. If
  deliveries are high, RabbitMQ is not the bottleneck.
- **Are workers slow, or is work being discarded?** Compare *deliver*,
  *redelivered*, and *ack* rates side by side. A healthy worker acknowledges
  roughly as many messages as it receives.
- **Is the whole pipeline affected, or just one queue?** Check `shipping`,
  `email`, and `reporting` in the Management UI or **Explore** (MetricsQL)
  to isolate the blast radius.

## Your job

1. Press **Start incident**. The order pipeline runs normally for a few
   minutes so you can observe the healthy baseline, then something shifts.
   The incident runs for 15 minutes.
2. Pinpoint **when** the behavior changed (to the minute), **where** the
   fault is isolated, and **what** is happening to the messages.
3. Prove your finding with a MetricsQL query in **Explore**.

"Busy but not making progress" means work is being done and thrown away.
Compare what is delivered with what is acknowledged.

> [!WARNING]
> Don't build your only alert on the redelivered flag. On RabbitMQ 3.13.7 a
> classic queue that lost transient messages in a node restart stops marking
> requeued messages as redelivered, so its redelivery rate reads zero during a
> loop like this one. Deliveries far above acks is the signal that survives.
> Reproduced in this lab: `course/evidence/redelivered_after_recovery.out`.
