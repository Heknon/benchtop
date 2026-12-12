---
title: Blips every few minutes
summary: Checkout sees a short burst of errors from inventory every couple of minutes, then it recovers on its own.
kind: incident
minutes: 15
concepts:
- investigation
- metrics
assumes:
- MetricsQL basics
- RED method
sources:
  - "scenarios/shop/app.py#_leak"
  - "scenarios/shop/app.py#set_chaos"
  - "scenarios/shop/app.py:215"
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
    load: 5
  - at:
      min: 150
      max: 420
    fault: true
    set:
      inventory:
        leak_mb_per_min: 150
hints:
- "Check whether the periodic error bursts line up with process restarts: count distinct `service_instance_id` values for `inventory` over the last 15 minutes."
- "If new `service_instance_id` values keep appearing, something is killing and restarting the process. Browse `process_*` resource metrics for `inventory`."
- "Plot `process_memory_usage_bytes{service_name=\"inventory\"}` over 15 minutes and look at the shape of the curve right before each drop."
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the problem start? (to the minute)
    tolerance_s: 60
    hint: "Do not just mark a later error blip—look at `process_memory_usage_bytes` to find the exact minute the first steady climb began."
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
    explanation: "`checkout` sees intermittent upstream failures, but `inventory` is the service actually crashing and dropping in-flight requests every couple of minutes."
    hint: "Check which service is flapping, churning through new `service_instance_id`s, and dropping in-flight requests on a regular cycle."
  - id: mechanism
    prompt: What is happening?
    options:
    - id: leak
      label: Memory grows until the process is killed and restarts, dropping in-flight requests
    - id: cron
      label: A scheduled job runs every few minutes
    - id: gc
      label: Garbage-collection pauses
    - id: deps
      label: A dependency fails periodically
    answer: leak
    explanation: "`inventory` is leaking ~150 MB/min until it hits its memory limit, gets OOMKilled, and restarts—producing a textbook sawtooth on `process_memory_usage_bytes`. Each restart spawns a new `service_instance_id`, resets process counters to zero, and drops in-flight requests (triggering the brief error-rate alert). On-call takeaway: never dismiss self-resolving flapping alerts—check instance churn and memory sawtooths immediately."
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that returns the highest memory inventory reached in the last 10 minutes.
    must_include:
    - process_memory
    expect:
      value:
        gt: 200000000
    hint: '`max_over_time` of `process_memory_usage_bytes` for inventory.'
    placeholder: max_over_time(process_memory_usage_bytes{service_name="inventory"}[10m])
    explanation: "`max_over_time(process_memory_usage_bytes{service_name=\"inventory\"}[10m])` captures the peak memory reached right before an OOMKill—even if the process just restarted and current memory looks low again."
    must_match:
    - pattern: service_name\s*=\s*"inventory"
      message: Filter to inventory (`service_name="inventory"`).
    - pattern: \bmax_over_time\s*\(|\bmax\s*\(
      message: The question asks for the highest value; use `max_over_time` over the window.
    mistakes:
    - pattern: \bsum\s*\(|sum_over_time|avg_over_time
      message: That adds up or averages memory samples; the question asks for the peak.
---

**#alerts**: *inventory error rate > 1%: firing… resolved… firing… resolved.*

Every couple of minutes, `checkout` sees a short burst of errors from `inventory`, then everything goes back to green on its own. Self-healing alerts are tempting to silence as "transient noise"—until you realize a repeating cycle always has a concrete driver.

## Your mission

Investigate this incident using **metrics only** (Grafana dashboards, Explore, and MetricsQL). Logs and traces are off-limits.

1. Press **Start incident**. The shop runs cleanly at first, then the periodic blips begin partway through the 15-minute window.
2. Determine **when** the underlying issue started (to the minute), **which service** is the root cause, and **what mechanism** causes the repeating bursts.
3. Write a MetricsQL query that captures the peak resource evidence.

## How to investigate flapping, periodic alerts

When errors spike on a regular cadence and recover by themselves, test four classic hypotheses: a **scheduled job**, **GC pauses**, a **flaky dependency**, or a **process crash/restart loop**.

You can tell them apart with metrics alone:

- **Check for process restarts:** without logs, restarts leave two unmistakable footprints in time-series data:
  1. **Counter resets** — raw monotonically increasing counters suddenly drop back to zero.
  2. **Instance identity churn** — look at `service_instance_id` on the affected service. A healthy single replica has one ID; a crashing replica spawns a fresh `service_instance_id` every time it restarts.
- **Inspect runtime resource trends:** browse `process_*` metrics in Grafana Explore over a full 15-minute window. Look for a resource climbing steadily and resetting to a lower baseline right when each error burst fires—a sawtooth pattern tells you *why* the process is dying.
- **Find the true onset time:** the *first error burst* happens only *after* a resource hits its ceiling. Look back at the underlying ramp to find the exact minute the curve first left its flat baseline.

> [!TIP]
> If a process just restarted, an instant query of its current resource usage will look healthy again. Use range aggregations like `max_over_time(...[10m])` to prove how high it climbed before resetting. Try investigating before opening the hints below.

