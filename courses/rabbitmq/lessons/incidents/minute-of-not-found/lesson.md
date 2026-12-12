---
title: A minute of NOT_FOUND
summary: For about a minute, services got NOT_FOUND for their queues. Then it fixed itself.
kind: incident
minutes: 15
concepts: [partitions, ha-policies, key-metrics]
assumes: [Network partitions, Mirrored queues with a policy]
tools: [victoriametrics:dashboards, victoriametrics:explore]
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 40
    set:
      orders: {ha_pattern: "^(billing|email|reporting)$"}
  - at: {min: 150, max: 420}
    fault: true
    set:
      cluster: {node_disconnect: rmq3}
  - after: 100
    resolved: true
    set:
      cluster: {node_connect: rmq3}
hints:
- Which queues were affected? What do they have in common?
- Look at each node's uptime and scrape status around the time of the errors.
- What does `pause_minority` do to a node that can't see the others?
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the errors start? (to the minute)
    tolerance_s: 90
  - id: cause
    prompt: Which node was unavailable?
    options:
    - {id: rmq1, label: "`rmq1`"}
    - {id: rmq2, label: "`rmq2`"}
    - {id: rmq3, label: "`rmq3`"}
    - {id: none, label: None; the clients were misconfigured}
    answer: rmq3
    explanation: rmq3 lost its network, saw itself in a minority and paused.
  - id: mechanism
    prompt: Why did `shipping` return NOT_FOUND, but `billing` and `email` kept working?
    options:
    - {id: unmirrored, label: "`shipping` lives on rmq3 with no mirror; while rmq3 was paused the queue had no running copy, so declaring or consuming it failed"}
    - {id: deleted, label: "`shipping` was deleted and recreated"}
    - {id: perms, label: Shipping's permissions changed}
    - {id: alarm, label: rmq3 had a memory alarm}
    answer: unmirrored
    explanation: >-
      Under `pause_minority` a node that can't reach the majority stops
      itself; that avoids a split brain. A mirrored queue fails over to a
      mirror on a running node. A queue with no mirror is unreachable until
      its node returns: clients get `NOT_FOUND - home node ... is down or
      inaccessible`, and messages routed to it meanwhile are dropped. Here
      the `ha-pipeline` pattern leaves `shipping` out.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that returns 0 if rmq3 was down at any point in the last 10 minutes and 1 if it never was.
    must_include: [rmq3]
    expect:
      value: {lt: 0.5}
    hint: "`up` is 1 when a scrape succeeds. Take its minimum over the window."
    placeholder: min_over_time(up{job="rabbitmq", node="rmq3"}[10m])
    explanation: That's the minute.
    mistakes:
    - pattern: ^\s*up\s*\{
      message: "`up` right now is 1 again. You need its lowest value over the window."
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_node_monitor.beam"
- "plugins/scenarios/pipeline/app.py"
---

**#platform, 13:12**: *"for about a minute several services got NOT_FOUND for
their queues, then it fixed itself. Nobody deployed."*

A brief burst of `NOT_FOUND` errors is unsettling: it looks as if someone
deleted a production queue and recreated it—yet nobody ran a deploy or
touched the broker, and by the time anyone opens the dashboard, every queue
is back and healthy. Self-healing incidents are the easiest to shrug off and
the most dangerous to ignore, because whatever broke for a minute will break
again.

## How to investigate

Reconstruct what vanished during that window and why only part of the
pipeline felt it:

- **Did all three broker nodes stay up and reachable?** Check per-node scrape
  status, uptime, and cluster events in **Grafana** and **Explore**
  (MetricsQL), and inspect node logs with `rabbitmq-diagnostics log_tail -N 50`.
- **Which queues failed, and which kept working?** Compare error rates and
  processing dips across `billing`, `shipping`, `email`, and `reporting`.
- **What do the affected and unaffected queues have in common?** In the
  **Management UI** (**Queues** and **Admin → Policies**), compare each
  queue's home node and replication policy to see why some survived intact.

## Your job

1. Press **Start incident**. The pipeline runs normally for a few minutes,
   then the brief outage hits and recovers on its own. The incident runs for
   15 minutes.
2. Find **when** the errors started, **which** node was unavailable, and
   **why** only some queues returned `NOT_FOUND`.
3. Prove the node outage window with a MetricsQL query in **Explore**.

> [!TIP]
> "It fixed itself" is a clue. Something came back.
