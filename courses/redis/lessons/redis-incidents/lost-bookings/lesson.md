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
- Plot each node's `role` (`redis_instance_info`) and `redis_connected_replicas` across the incident. Which node was primary before the failover, which is now, and did both ever report primary at the same time?
- Line up `gigtix_orders_lost` with the failover timeline. Where did `checkout`'s writes go before the old primary rejoined, and what happens to a node's data when it becomes a replica?
- Check `CONFIG GET min-replicas-*` in the console. What configuration makes an isolated primary stop accepting writes when it loses contact with its replicas?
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
      A 45-second network partition cut the old primary off from its replica and the
      Sentinels while leaving its path to the application servers open. After 3
      seconds, the Sentinels promoted the replica; meanwhile, `checkout`'s existing
      connections still reached the old primary, which still believed it was primary
      and acknowledged every `XADD orders`. When the partition healed, Sentinel
      reconfigured the old primary as a replica of the new primary, triggering a full
      resync that wiped its dataset and discarded every booking written during the
      split. In production you confirm this with `redis_instance_info{role="primary"}`
      overlapping on two nodes, `redis_connected_replicas` dropping to 0 on the old
      primary, and `gigtix_orders_lost` jumping once the old primary rejoins. Async
      replication lag adds a small window at promotion, but the bulk of the loss
      happened *after* failover.
  - id: mechanism
    prompt: What setting would have made the isolated primary refuse those writes, so that checkout saw errors instead of losing bookings?
    options:
    - {id: minrep, label: "`min-replicas-to-write 1` with `min-replicas-max-lag`, so a primary with no replica in reach rejects writes"}
    - {id: appendonly, label: "`appendonly yes`, so every acknowledged write is on the old primary's disk and survives rejoining"}
    - {id: quorum, label: "A higher Sentinel quorum, so that one isolated primary can never be replaced by a vote"}
    - {id: readonly, label: "`replica-read-only no`, so the old primary keeps its own writes when it becomes a replica"}
    answer: minrep
    explanation: >-
      With `min-replicas-to-write 1` and `min-replicas-max-lag 10`, a primary that
      receives no replica acknowledgement for 10 seconds rejects writes with a
      `NOREPLICAS` error, capping the split-brain window and forcing clients to
      reconnect through Sentinel. You can verify whether this guard is active with
      `CONFIG GET min-replicas-*`. Persistence (`appendonly yes`) does not save
      split-brain writes because a demoted primary overwrites its local state with
      the new primary's dataset on resync, and raising Sentinel quorum only delays
      failover without stopping the isolated primary. Note that `min-replicas-*`
      bounds loss (trading write availability if all replicas fail) rather than
      making replication synchronous (`WAIT` does that per write); for zero-loss
      order ledgers, use a consensus-backed database.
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
    explanation: >-
      For roughly half a minute, two nodes reported `role="primary"` at the same
      time—classic split-brain—each accepting writes from different clients. Every
      booking written to the isolated old primary during that overlap was wiped
      when it rejoined as a replica.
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

In normal operation, `gigtix` runs one Redis primary and one replica monitored
by three Sentinels (quorum 2, marking a node down after 3 seconds). Services
discover the current primary via Sentinel and append confirmed bookings to the
`orders` stream. A background audit compares orders acknowledged to customers
against what `orders` actually holds and reports any missing entries in
`gigtix_orders_lost`.

## How to investigate

- **Reconstruct the failover timeline**: On the *gigtix* dashboard in
  **Grafana** and in **Explore**, plot `redis_instance_info` (by `node` and
  `role`), `redis_connected_replicas`, and `gigtix_redis_failovers_total`. Pay
  close attention to the transition window: did the old primary step down
  before the new one was promoted, or did both claim primary at once?
- **Correlate lost bookings with topology changes**: Plot `gigtix_orders_lost`
  alongside node roles and key counts to see whether orders disappeared before
  the failover, at the instant of promotion, or when the topology healed.
- **Inspect current roles and write safeguards**: In the console, `ROLE` and
  `INFO replication` show the primary's view (`@replica ROLE` queries the
  replica). `@sentinel SENTINEL MASTER lab` and `@sentinel SENTINEL REPLICAS
  lab` show what Sentinel sees, and `CONFIG GET min-replicas-*` reveals whether
  a disconnected primary is configured to refuse writes.

## Your job

1. Press **Start incident**. gigtix runs normally for a few minutes before
   something changes; the incident runs for 15 minutes.
2. Determine **when** the trouble began, **where** the missing bookings went,
   and **what** configuration would have prevented the loss.
3. Prove your finding with a MetricsQL query in **Explore**.
