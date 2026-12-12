---
title: It's only some customers
summary: Error rate rose a little after this morning's deploys. Support says it's only certain customers.
kind: incident
minutes: 15
concepts:
- investigation
- metrics
assumes:
- MetricsQL basics
- RED method
sources:
  - "scenarios/shop/app.py#checkout"
  - "scenarios/shop/app.py#set_chaos"
  - "scenarios/shop/app.py:238"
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
      checkout:
        version: 1.5.0
        gold_error_rate: 0.7
hints:
- "Compare 5xx error rates per `service_name`, then split by `service_version` to correlate the errors with a specific rollout."
- "The aggregate error rate looks small because only a slice of traffic is affected. Browse `shop_*` business metrics for labels that segment customers."
- "Inspect `shop_checkouts_total` split by `outcome` and `app_user_tier`."
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the problem start? (to the minute)
    tolerance_s: 60
    hint: "Plot 5xx errors (or failed checkouts) with a `1m` rate window and mark the minute they first rise above zero."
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
    answer: checkout
    explanation: "`storefront` also returns 5xx to users, but only because `checkout` is failing underneath it. Splitting by `service_version` confirms `checkout` 1.5.0 introduced the errors while `payments` and `inventory` stayed clean."
    hint: "Check which service's new `service_version` started emitting 5xx errors directly, rather than merely propagating a downstream failure."
  - id: mechanism
    prompt: What is happening?
    options:
    - id: release
      label: The new checkout release fails for gold-tier customers only
    - id: payments
      label: Payments rejects gold-tier cards
    - id: capacity
      label: Checkout is overloaded
    - id: all
      label: Every customer is affected a little
    answer: release
    explanation: "`checkout` 1.5.0 fails 70% of requests for `gold`-tier customers while other tiers succeed normally. Because gold users are a fraction of total traffic, the aggregate error rate looked small—a textbook segmented outage. On-call takeaway: always slice errors by `service_version` and high-value customer segments so VIP outages don't hide in global averages."
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows which customer tier the failed checkouts come from.
    must_include:
    - shop_checkouts_total
    expect:
      top:
        app_user_tier: gold
      value:
        gt: 0.1
    hint: Rate of `shop_checkouts_total{outcome="failed"}` split by `app_user_tier`.
    placeholder: sum by (app_user_tier) (rate(shop_checkouts_total{outcome="failed"}[5m]))
    explanation: "Slicing `rate(shop_checkouts_total{outcome=\"failed\"}[5m])` by `app_user_tier` makes the blast radius unmistakable—failures concentrate almost entirely in `gold`, giving you immediate justification to roll back `checkout` 1.5.0."
    must_match:
    - pattern: outcome\s*=\s*"failed"
      message: Count the failed checkouts (`outcome="failed"`), so the top row is where failures come from.
    - pattern: \b(rate|increase|irate)\s*\(
      message: These are counters; take their `rate()` over a short window first, or the result is a total since each process started.
    mistakes:
    - pattern: \bcount\s*(by|\()
      message: '`count` counts series, which is the same for every tier. Take the rate of failures.'
    - pattern: \b(bottomk|topk)\s*\(
      message: Pick the tier from the failure numbers themselves, not by ranking traffic.
---

**#deploys**: *payments 2.3.1, inventory 3.4.0 and checkout 1.5.0 rolled out this morning.*
**#support, 09:41**: *"Some customers can't check out. Others are fine. Can't see a pattern."*

Three services shipped this morning, and the global error rate only ticked up slightly. Rolling back everything blindly wastes time—your job is to isolate the bad release and figure out *who* is actually getting hit.

## Your mission

Investigate this incident using **metrics only** (Grafana dashboards, Explore, and MetricsQL). Logs and traces are off-limits.

1. Press **Start incident**. The shop runs cleanly at first, then something changes partway through the 15-minute window.
2. Find **when** errors started (to the minute), **which service** caused them, and **what pattern** explains why only some customers fail.
3. Prove which customer segment is affected with a MetricsQL query.

## How to investigate a partial post-deploy regression

When multiple deploys land and support reports "only some users are broken," aggregate dashboards will lie to you by averaging affected users with everyone else. Slice systematically:

- **Find where 5xx originates:** plot 5xx error rates per `service_name`. Remember that an upstream service returning 5xx might just be forwarding a failure from a dependency—check the deepest service emitting errors.
- **Test the deploy hypothesis:** split errors by `service_version` (e.g., `sum by (service_name, service_version) (...)`). If errors appear on a new version while the old version had zero, you have a strong deploy correlation.
- **Segment beyond HTTP labels:** standard HTTP metrics rarely carry business context. Browse domain metrics (look for `shop_*` metrics in Explore) and inspect their label keys—splitting failures by customer or request attributes reveals whether a specific cohort is taking the hit.
- **Pinpoint onset time:** use a **`[1m]` rate window** on the error rate so the rollout boundary shows up as a crisp step.

> [!TIP]
> A 5% global error rate sounds minor—until you discover it is a 70% error rate for your highest-value customer segment. Always slice by business dimensions when support says "not everyone." Try investigating before opening the hints below.

