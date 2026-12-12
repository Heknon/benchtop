---
title: Checkout times out, consumers are fine
summary: Publishers hang, yet every consumer is healthy and the queues drain.
kind: incident
minutes: 15
concepts: [memory-watermark, credit-flow, key-metrics]
assumes: [The memory alarm, The metrics that matter]
tools: [victoriametrics:dashboards, victoriametrics:explore]
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 40
  - at: {min: 150, max: 420}
    fault: true
    set:
      shipping: {slow_ms: 250}
  - after: 40
    set:
      cluster:
        memory_watermark: {node: rmq3, value: 50MB}
hints:
- The consumers are fine. What would stop a publisher without stopping a consumer?
- Look at each node's alarms.
- A resource alarm on one node blocks publishing connections on every node.
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did publishing stop? (to the minute)
    tolerance_s: 90
    hint: Look at the publish rate, not the consume rate.
  - id: cause
    prompt: Which node raised the alarm?
    options:
    - {id: rmq1, label: "`rmq1`"}
    - {id: rmq2, label: "`rmq2`"}
    - {id: rmq3, label: "`rmq3`"}
    - {id: none, label: No node has an alarm}
    answer: rmq3
    explanation: "`rmq3` crossed its memory watermark. It hosts `shipping`, whose backlog grew when its consumers slowed down."
  - id: mechanism
    prompt: Why do publishers connected to `rmq1` hang too?
    options:
    - {id: cluster, label: A memory or disk alarm on any node blocks publishing connections on all nodes}
    - {id: route, label: Messages published on rmq1 are routed through rmq3}
    - {id: tcp, label: rmq1's TCP buffers filled up}
    - {id: confirms, label: The publisher waits for confirms from rmq3}
    answer: cluster
    explanation: >-
      Resource alarms are cluster-wide. Every node stops reading from
      publishing connections (their state shows `blocked`) until the alarm
      clears, so one slow consumer's backlog on one node stops every
      publisher. Consumers keep working: that is how the alarm is meant to
      clear.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows which node has a memory alarm, one series per node.
    must_include: [alarm]
    expect:
      value: {gte: 1}
      top: {node: rmq3}
    hint: "`rabbitmq_alarms_memory_used_watermark` is 1 on a node with the alarm."
    placeholder: max by (node) (...)
    explanation: That's the alarm that blocks every publisher.
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_alarm.beam"
- "metric:rabbitmq_alarms_memory_used_watermark"
- "course/evidence/alarms_and_defaults.py"
---

**#orders-api, 15:03**: *"checkout requests time out. RabbitMQ's consumers are
all fine, the queues are draining. Is it our API?"*

Checkout is down for customers, and the API team is about to roll back their
last deploy because downstream workers look completely healthy. On the
surface, blaming the API makes sense: if RabbitMQ were broken, wouldn't
consumers be failing too? In practice, a broker can look half-healthy while
deliberately refusing new work.

## How to investigate

Rule out the API before anyone rolls back a healthy release. Test these
questions across the cluster:

- **Are publish calls failing, or are connections being held back?** Open the
  **Management UI** → **Connections** tab and inspect the state of
  publishing connections versus consuming connections.
- **Is the stall limited to one broker node, or cluster-wide?** Use the
  **Grafana** RabbitMQ dashboard and **Explore** (MetricsQL) to compare
  publish rates and consumer rates across `rmq1`, `rmq2`, and `rmq3`.
- **Is something unhealthy on a node that isn't obviously involved?** Check
  the **Management UI** → **Overview** page for node-level status, resource
  usage, and active alarms, and check whether any queue recently started
  backing up.

## Your job

1. Press **Start incident**. Watch the pipeline run normally for a few
   minutes to establish a baseline, then spot when publishing stops. The
   incident runs for 15 minutes.
2. Find **when** publishing stopped, **where** the root cause sits, and
   **why** publishers across the cluster are affected.
3. Prove your diagnosis with a MetricsQL query in **Explore**.

> [!TIP]
> When the symptom is in one place and nothing there looks wrong, ask what
> RabbitMQ does on purpose that looks like a hang.
