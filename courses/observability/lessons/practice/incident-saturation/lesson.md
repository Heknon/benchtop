---
title: Slow, but nothing's failing
summary: Latency is up across the shop since a traffic spike, with no errors anywhere.
kind: incident
minutes: 15
concepts:
- investigation
- metrics
assumes:
- MetricsQL basics
- RED method
sources:
  - "scenarios/shop/app.py#_observe_pool"
  - "scenarios/shop/app.py#set_chaos"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools:
- victoriametrics:dashboards
- victoriametrics:explore
incident:
  duration_s: 900
  metrics_only: true
  timeline:
  - at: 0
    load: 4
  - at:
      min: 150
      max: 420
    fault: true
    load: 9
    set:
      inventory:
        pool_size: 1
hints:
- "Error rates are flat, so compare p95/p99 latency per `service_name` to see which services slowed down."
- "Upstream services slow down when they block waiting on a downstream dependency. Trace the call graph down to the deepest service whose own latency spiked."
- "On that bottleneck service, browse metric names in Explore for resource or client queueing—especially `db_client_*` metrics."
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the problem start? (to the minute)
    tolerance_s: 60
    hint: "Plot request rate or p95 latency with a `1m` rate window (or inspect the saturation gauge directly) to spot the exact minute it breaks away from baseline."
  - id: cause
    prompt: Which service is the root cause, not just where the symptom shows?
    options:
    - id: storefront
      label: '`storefront`'
    - id: checkout
      label: '`checkout`'
    - id: inventory
      label: '`inventory`'
    - id: payments
      label: '`payments`'
    answer: inventory
    explanation: "`storefront` and `checkout` only look slow because they wait synchronously on `inventory`. Tracing latency down the call graph isolates `inventory` as the actual bottleneck."
    hint: "Follow the call graph down from the edge: which leaf service actually holds the resource that is queueing requests?"
  - id: mechanism
    prompt: What is happening?
    options:
    - id: pool
      label: Inventory's database connection pool is saturated, so requests queue for a connection
    - id: cpu
      label: Every service ran out of CPU
    - id: errors
      label: A dependency is failing intermittently
    - id: network
      label: Network latency between services rose
    answer: pool
    explanation: "Under the higher traffic load, `inventory`'s database connection pool (shrunk to 1 connection) saturated completely. Incoming requests queued up waiting for a free connection instead of failing, driving latency up across every upstream caller while 5xx stayed near zero. On-call takeaway: saturation shows up as queueing latency long before errors—pair RED dashboards with USE queue-depth metrics."
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows requests waiting for a database connection.
    must_include:
    - pending
    expect:
      value:
        gt: 2
    hint: Look for a `db_client_connection_*` metric about pending requests.
    placeholder: db_client_connection_pending_requests
    explanation: "`db_client_connection_pending_requests` is a direct saturation gauge: any sustained value above 0 means requests are waiting in line for a database connection. Including it in the write-up separates root cause (pool exhaustion) from symptom (high HTTP latency)."
    mistakes:
    - pattern: \bcount\s*\(
      message: '`count()` counts series, not waiting requests: it is 1 on a healthy shop too.'
    - pattern: \b(rate|increase|irate|deriv)\s*\(
      message: Pending requests is a gauge (a level, not a counter); read its value, or its max over a window.
    - pattern: \+
      message: Adding other metrics hides the signal; show the pending requests on their own.
    - pattern: \[\s*(\d+[hdw]|(1[6-9]|[2-9]\d|\d{3,})m)\s*\]
      message: That window reaches back before this incident. Look at the last few minutes.
---

**#marketing, 11:05**: *"Newsletter went out at 11:00, traffic is up."*
**#support, 11:09**: *"Site feels slow."*

Error-rate alerts are completely quiet. Nothing is returning 5xx, yet customers are feeling a clear slowdown across the shop.

## Your mission

Investigate this incident using **metrics only** (Grafana dashboards, Explore, and MetricsQL). Logs and traces are off-limits.

1. Press **Start incident**. The shop starts at normal traffic, then conditions change partway through the 15-minute window.
2. Find **when** the slowdown started (to the minute), **which service** is the bottleneck, and **what resource** is saturating.
3. Write a MetricsQL query that proves the bottleneck directly.

## How to investigate "slow, zero errors" under load

When traffic climbs and latency follows with zero errors, RED metrics only tell you *where* the pain is—not *why*. You need to bridge from **RED** (Rate, Errors, Duration) to **USE** (Utilization, Saturation, Errors):

- **Confirm the load shift and map latency:** plot request rate and p95/p99 latency per `service_name`. Verify that errors are flat, and note which services slow down together.
- **Walk down the call graph:** a slow leaf service makes every synchronous caller look slow too. Don't stop at the edge—find the deepest service whose own latency jumped.
- **Hunt for saturation (queues):** once you identify the bottleneck service, switch to Grafana Explore's metric browser and inspect its resource metrics (CPU, memory, threads, client connection pools). Look for a gauge that tracks **waiting/pending work**—queues are the cleanest signature of saturation.
- **Pinpoint onset time:** use a **`[1m]` rate window** on latency or traffic, or read the saturation gauge directly, to nail the exact minute things crossed the knee of the curve.

> [!TIP]
> Be careful with metric types: request counts are counters (use `rate()`), while queue depths and pool usage are **gauges** (read their value directly—never wrap a gauge in `rate()`). Try investigating before opening the hints below.

