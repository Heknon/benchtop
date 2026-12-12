---
title: One hot node
summary: rmq1 is pegged while rmq2 and rmq3 idle. Bigger VMs?
kind: incident
minutes: 12
concepts: [connection-churn, connections-channels, key-metrics]
assumes: [One connection, many channels, The metrics that matter]
tools: [victoriametrics:dashboards, victoriametrics:explore]
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 40
  - at: {min: 150, max: 420}
    fault: true
    set:
      orders: {connection_per_publish: true, node: rmq1}
hints:
- Message rates are the same as before. What else costs a node CPU?
- Look at connections opened and closed per second, per node.
- Which client opens them? The management UI shows each connection's name.
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did rmq1 get hot? (to the minute)
    tolerance_s: 60
  - id: cause
    prompt: Which client is responsible?
    options:
    - {id: orders, label: "The `orders` publisher"}
    - {id: billing, label: "The `billing` consumers"}
    - {id: reporting, label: "The `reporting` batch job"}
    - {id: lab, label: The management UI}
    answer: orders
    explanation: Its connection name, `pipeline-orders`, appears and disappears on rmq1 dozens of times a second.
  - id: mechanism
    prompt: What is happening?
    options:
    - {id: churn, label: "The publisher opens a new connection for every message: TCP, AMQP handshake, authentication and channel setup each time"}
    - {id: load, label: Message volume tripled}
    - {id: queue, label: A queue on rmq1 got large}
    - {id: gc, label: rmq1 is garbage collecting a large backlog}
    answer: churn
    explanation: >-
      Opening a connection costs far more than publishing a message. At 40
      orders a second that's 40 handshakes and authentications a second, all
      on the node the client lists first. Bigger VMs would hide it until the
      rate doubles. Open one long-lived connection per process and reuse it.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that returns the rate of new connections per second on each node.
    must_include: [connections_opened]
    expect:
      value: {gt: 10}
      top: {node: rmq1}
    hint: "`rabbitmq_connections_opened_total` is a counter per node."
    placeholder: sum by (node) (rate(...[2m]))
    explanation: Dozens of connections a second, all on rmq1.
    must_match:
    - pattern: \b(rate|increase|irate)\s*\(
      message: That's a counter; take its `rate()`.
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_queue_location.beam"
- "plugins/scenarios/pipeline/app.py"
---

**#infra, 09:30**: *"rmq1 is pegged at 100% CPU, rmq2 and rmq3 are idle. Do we
need bigger VMs?"*

The infrastructure team is ready to resize the cluster before peak traffic
hits. A single overloaded node looks like a classic capacity or queue-placement
problem—maybe too many heavy queues landed on `rmq1`, or traffic spiked.
Scaling up hardware is fast, but if a client anti-pattern is burning the CPU,
bigger VMs will only buy a few weeks before the same node pegs again.

## How to investigate

Check what `rmq1` is actually spending its CPU on before approving larger
instances:

- **Did message traffic spike or skew onto `rmq1`?** Compare publish, deliver,
  and ack rates across all three nodes on the **Grafana** RabbitMQ dashboard
  or in **Explore** (MetricsQL).
- **Is `rmq1` holding a huge backlog or paging to disk?** Check per-node
  queue depths and memory usage in the **Management UI** → **Overview** and
  **Queues** tabs.
- **What non-message work is happening on `rmq1`?** Look at connection and
  channel activity per node in **Grafana**, then check the **Management UI**
  → **Connections** tab to see which client names are active on `rmq1`.

## Your job

1. Press **Start incident**. Watch the healthy baseline for a few minutes,
   then spot when `rmq1`'s load profile changes. The incident runs for 15
   minutes.
2. Find **when** `rmq1` got hot, **which** client is responsible, and
   **what** it is doing.
3. Prove it with a MetricsQL query in **Explore**.

> [!TIP]
> Before buying hardware, check the message rates. If they didn't change,
> something other than messages is costing the CPU.
