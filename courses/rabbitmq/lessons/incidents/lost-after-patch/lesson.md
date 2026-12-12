---
title: Orders lost after patching
summary: After last night's restart of rmq2, some orders never reached billing.
kind: incident
minutes: 15
concepts: [ha-policies, persistence, key-metrics]
assumes: [Mirrored queues with a policy, Persistent messages]
tools: [victoriametrics:dashboards, victoriametrics:explore]
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 40
    set:
      orders: {transient: true, ha_pattern: "^(shipping|email|reporting)$"}
  # Billing's consumers pause for a deploy, so its queue holds two minutes of orders
  # when the patch reboot hits rmq2.
  - at: {min: 90, max: 360}
    set:
      billing: {stopped: true}
  - after: 120
    fault: true
    set:
      cluster: {node_restart: rmq2}
      billing: {stopped: false}
  - after: 30
    resolved: true
hints:
- Billing processed fewer orders than were published. When did the gap open?
- Which node does `billing` live on, and does it have a mirror?
- What happens to a message on a restart if it wasn't published as persistent?
quiz:
  questions:
  - id: start
    kind: time
    prompt: When were the orders lost? (to the minute)
    tolerance_s: 60
  - id: cause
    prompt: Why did a restart of rmq2 lose billing's messages but not shipping's?
    options:
    - {id: unmirrored, label: "`billing` matches no `ha-mode` policy, so its only copy was on rmq2"}
    - {id: consumers, label: "Billing's consumers were connected to rmq2"}
    - {id: disk, label: "rmq2's disk was full"}
    - {id: bug, label: A RabbitMQ bug during restarts}
    answer: unmirrored
    explanation: The `ha-pipeline` policy's pattern leaves `billing` out. Every other queue has a mirror on another node.
  - id: mechanism
    prompt: The `billing` queue is durable and came back after the restart. Why was it empty?
    options:
    - {id: transient, label: "The messages were published transient (`delivery_mode` 1); a durable queue keeps only persistent messages across a restart"}
    - {id: ttl, label: The messages expired while the node was down}
    - {id: purge, label: The restart purges queues}
    - {id: dlx, label: They were dead-lettered}
    answer: transient
    explanation: >-
      Durability is two settings: a durable queue survives a restart, and only
      persistent messages in it survive with it. The publisher also sent
      every message routed to billing while rmq2 was down into nothing. Fix
      all three: publish persistent with confirms, cover every queue with a
      policy, and drain a node before restarting it.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Every order goes to both email and billing. Write a query that returns how many more orders email processed than billing over the last 10 minutes.
    must_include: [email, billing]
    expect:
      value: {gt: 1000}
    hint: Subtract billing's processed increase from email's, both over `[10m]`.
    placeholder: sum(increase(pipeline_processed_total{role="email"}[10m])) - sum(increase(...billing...[10m]))
    explanation: That's the gap finance noticed. Email's queue is mirrored, so the restart cost it nothing.
    must_match:
    - pattern: \bincrease\s*\(
      message: You need a count over the window, so use `increase()`, not `rate()`.
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_mirror_queue_slave.beam"
- "course/evidence/node_failure.plain.out"
---

**#orders, 08:05**: *"after last night's patching of rmq2, finance says some
orders never reached billing."* Billing shipped a deploy around the same time;
its consumers were paused for a couple of minutes.

Routine OS patching on a single broker node isn't supposed to drop orders—and
none of the other services (`shipping`, `email`, `reporting`) reported missing
data. Because billing deployed around the same window, it is tempting to
blame the consumer deploy and move on. Your job is to reconstruct what
actually happened during that restart so the same gap doesn't reopen on the
next maintenance window.

## How to investigate

Combine the timeline in metrics with the cluster's actual queue and policy
configuration:

- **When did the gap open, and how many orders are missing?** Compare
  processing counts across `billing` and the other order services in
  **Grafana** or **Explore** (MetricsQL).
- **Why did restarting `rmq2` hit `billing` but spare the other queues?**
  Check each queue's home node, replication status, and matching policy in
  the **Management UI** (**Queues** and **Admin → Policies**) or via
  `rabbitmqctl list_queues name policy`.
- **Why was `billing` empty when it came back?** A durable queue survives a
  node restart, but queue durability is only half the story—check how
  messages are being published and what properties they carry.

## Your job

1. Press **Start incident**. The incident runs for 15 minutes; the pipeline
   starts normally, then billing pauses briefly before the patch restart hits
   `rmq2`.
2. Find **when** the orders were lost, **why** only billing lost them, and
   **what** made the data loss possible.
3. Quantify the gap with a MetricsQL query in **Explore**.

> [!TIP]
> Look at the configuration as well as the graphs: `rabbitmqctl list_queues
> name policy` and the queue's page in the management UI show which policy
> applies, and which node holds the queue.
