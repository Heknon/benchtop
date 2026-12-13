---
title: Bookings gone after the failover
summary: After a Redis failover, some bookings are missing, though their customers have confirmation pages. Two app deploys went out today as well.
kind: incident
minutes: 14
stage: capstone
concepts: [split-brain, async-replication, topology-choice]
assumes: [Split brain]
tools: [victoriametrics:dashboards, victoriametrics:explore]
console:
  examples:
  - ROLE
  - INFO replication
  - "@replica ROLE"
  - "@sentinel SENTINEL MASTER lab"
  - "@sentinel SENTINEL REPLICAS lab"
  - CONFIG GET min-replicas-*
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 30
  - at: {min: 150, max: 420}
    fault: true
    set:
      redis: {partition: true, for_s: 45}
hints:
- Which node was primary before the failover, which one is now, and what happened to the first one?
- Plot each node's role and its connected replicas over the incident. Was there a moment when the old primary had not stepped down yet?
- Where did checkout's writes go during that moment, and what does a node do with its data when it rejoins as a replica?
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the trouble that led to the failover start? (to the minute)
    tolerance_s: 60
    hint: Look at each node's connected replicas and role on the dashboard, before the new primary appeared.
  - id: cause
    prompt: Where did the missing bookings go?
    options:
    - {id: oldprimary, label: "The old primary, cut off from the Sentinels but not the apps, kept taking them; rejoining discarded them"}
    - {id: deploy, label: "One of today's deploys writes orders to a new stream name, and the old reader no longer sees them"}
    - {id: lag, label: "The replica was a few seconds behind when the primary crashed, and those last seconds of writes never arrived"}
    - {id: trim, label: "The failover reset the stream's maximum length, and the new primary trimmed the oldest orders away"}
    answer: oldprimary
    explanation: >-
      The primary lost its links to the replica and the Sentinels (its network to the
      apps stayed up) for 45 seconds. The Sentinels saw it down after 3 seconds and
      promoted the replica. checkout's existing connections still reached the old
      primary, which still believed it was primary and acknowledged every `XADD
      orders`. When the network healed, the Sentinels made it a replica of the new
      primary; it dropped its dataset and copied the new primary's, losing every
      write it took alone. Lag at the moment of promotion adds a little to the loss,
      but nothing crashed: most lost bookings were written after the promotion.
  - id: mechanism
    prompt: What setting would have made the isolated primary refuse those writes, so that checkout saw errors instead of losing bookings?
    options:
    - {id: minrep, label: "`min-replicas-to-write 1` with `min-replicas-max-lag`, so a primary with no replica in reach rejects writes"}
    - {id: appendonly, label: "`appendonly yes`, so every acknowledged write is on the old primary's disk and survives rejoining"}
    - {id: quorum, label: "A higher Sentinel quorum, so that one isolated primary can never be replaced by a vote"}
    - {id: readonly, label: "`replica-read-only no`, so the old primary keeps its own writes when it becomes a replica"}
    answer: minrep
    explanation: >-
      With `min-replicas-to-write 1` and `min-replicas-max-lag 10`, a primary that has
      had no acknowledgement from a replica for 10 seconds refuses writes with an error,
      so an isolated primary stops accepting work within seconds and the client fails
      over too. It bounds the loss to about that lag; it does not make replication
      synchronous (`WAIT` after a write does, per write). Persistence doesn't help: the
      rejoining node replaces its data with the primary's, from disk or not. A quorum
      decides when to fail over, not what the old primary does meanwhile.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows the largest number of nodes reporting the primary role at the same moment over the last 15 minutes.
    must_include: [redis_instance_info]
    must_match:
    - {pattern: "_over_time\\(", message: "Now there is one primary again. Look across the whole 15 minutes: take the per-moment count of primaries, then its maximum over time (a subquery such as `[15m:15s]`)."}
    expect:
      value: {gte: 2, lt: 3}
    hint: "`redis_instance_info` has `node` and `role` labels, one series per node, value 1. Count (or sum) the series with `role=\"primary\"` at each moment, then take the maximum over 15 minutes."
    placeholder: max_over_time(sum(...)[15m:15s])
    explanation: For about half a minute two nodes reported the primary role at once, each accepting writes from different clients. Every write the old one took in that time was lost when it rejoined.
sources:
- "target/redis/src/sentinel.c#sentinelFailoverSelectSlave"
- "scenarios/gigtix/app.py#partition"
- "scenarios/gigtix/app.py#ledger_audit"
- "metric:redis_instance_info"
- "metric:redis_connected_replicas"
- "metric:gigtix_orders_lost"
---

**#incident, 22:40**: *"Redis failed over a few minutes ago, and now some
customers have confirmation pages for bookings that aren't in the system. Two
app deploys went out today, checkout's and holds'. Did one of them break
writes?"*

gigtix's Redis is a primary and a replica, watched by three Sentinels (quorum 2,
a node is declared down after 3 seconds). Every service asks the Sentinels where
the primary is and connects to it. Orders are appended to the `orders` stream.

## How to investigate

- **What did each node do, and when?** The *gigtix* dashboard in **Grafana**
  shows each node's role, its connected replicas, keys and memory.
  `redis_instance_info` (with `role`), `redis_connected_replicas` and
  `gigtix_redis_failovers_total` are in **Explore**. `gigtix_orders_lost` counts
  orders gigtix wrote that `orders` no longer holds.
- **What do the nodes say now?** In the console, `ROLE` and `INFO replication`
  ask the primary (`@replica ROLE` the replica). `@sentinel SENTINEL MASTER lab`
  shows the Sentinels' view, and `CONFIG GET min-replicas-*` the write safeguards.

## Your job

1. Press **Start incident**. gigtix runs normally for a few minutes, then
   something changes. The incident runs for 15 minutes.
2. Find **when** the trouble started, **where** the missing bookings went and
   **what** would have prevented the loss.
3. Prove it with a MetricsQL query in **Explore**.
