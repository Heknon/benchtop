---
title: More workers, same backlog
summary: The shipping backlog keeps growing even after the team doubled the workers.
kind: incident
minutes: 15
concepts: [prefetch, key-metrics]
assumes: [Prefetch, The metrics that matter]
tools: [victoriametrics:dashboards, victoriametrics:explore]
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 40
  - at: {min: 150, max: 420}
    fault: true
    set:
      shipping: {hoarder: true, workers: 4}
hints:
- Split the backlog into ready and unacked messages.
- Where are the unacked messages? Look at shipping's consumers in the management UI.
- One consumer has a prefetch of 0. What does 0 mean?
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the backlog start to grow? (to the minute)
    tolerance_s: 60
  - id: cause
    prompt: Where is the backlog?
    options:
    - {id: unacked, label: Unacknowledged, held by one consumer}
    - {id: ready, label: Ready in the queue, waiting for a consumer}
    - {id: dead, label: In the dead-letter queue}
    - {id: paged, label: Paged to disk on rmq3}
    answer: unacked
    explanation: Almost nothing is ready; thousands are unacked, all delivered to the same consumer.
  - id: mechanism
    prompt: What is happening?
    options:
    - {id: prefetch0, label: "One old worker runs with prefetch 0 (unlimited): the broker delivers it every message, and the new workers have nothing to take"}
    - {id: slow, label: All the workers got slower}
    - {id: sac, label: The queue has single active consumer on}
    - {id: alarm, label: A memory alarm throttles delivery}
    answer: prefetch0
    explanation: >-
      A prefetch of 0 means no limit. The broker pushes every ready message to
      that consumer as fast as the network allows, and it processes them one
      at a time. The other workers sit idle because nothing is ready. Set a
      prefetch (tens to a few hundred) on every consumer; adding consumers
      only helps when the messages are ready, not hoarded.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that returns how many of shipping's messages are delivered but not yet acknowledged.
    must_include: [shipping, unacked]
    expect:
      value: {gt: 300}
    hint: The per-queue metrics come from the `rabbitmq-detailed` job and carry a `queue` label.
    placeholder: sum(rabbitmq_detailed_queue_messages_unacked{queue="shipping"})
    explanation: The backlog isn't waiting in the queue; it's sitting in one consumer's buffer.
    mistakes:
    - pattern: ready
      message: Ready messages are the ones nobody holds yet. Look at the other half of the backlog.
sources:
- "metric:rabbitmq_queue_consumer_capacity"
- "plugins/scenarios/pipeline/app.py"
---

**#shipping, 11:15**: *"backlog keeps growing. We doubled the workers an hour
ago, nothing changed."*

Shipments are falling behind SLA. The shipping team followed the usual
playbook—see a growing queue, double the consumer replicas—yet throughput
barely budged and the backlog keeps climbing. Throwing more instances at a
queue only works when the new workers can actually get messages to process.

## How to investigate

Before scaling up again, figure out where the messages are sitting and why
the extra workers aren't helping:

- **Did incoming load outgrow the fleet, or did throughput stall?** Compare
  `shipping`'s publish rate against its acknowledge rate on the **Grafana**
  RabbitMQ dashboard or in **Explore** (MetricsQL).
- **Where in the queue is the backlog?** Open the **Management UI** →
  **Queues** → `shipping` and split the total depth into *ready* versus
  *unacked* messages.
- **Are all consumers sharing the work?** Scroll to the **Consumers** table
  on the `shipping` queue page. Check every consumer's channel settings,
  prefetch count, and delivery activity to see whether traffic is balanced.

## Your job

1. Press **Start incident**. Watch the pipeline run normally for a few
   minutes to see the baseline, then spot when the shipping backlog begins to
   climb. The incident runs for 15 minutes.
2. Find **when** the backlog started growing, **where** the queued messages
   actually are, and **why** adding more workers made no difference.
3. Prove your finding with a MetricsQL query in **Explore**.

> [!TIP]
> A queue's depth is two numbers: messages waiting (*ready*) and messages
> delivered but not acknowledged (*unacked*). They have different causes.
