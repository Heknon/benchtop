---
title: The p99 nobody saw
summary: Customers say checkout sometimes hangs. The average latency graph looks fine.
kind: incident
minutes: 15
concepts:
- investigation
- metrics
assumes:
- MetricsQL basics
- RED method
sources:
  - "scenarios/shop/app.py#reserve"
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
    load: 5
  - at:
      min: 150
      max: 420
    fault: true
    set:
      inventory:
        slow_sku: TEL-001
        slow_sku_ms: 1200
hints:
- "Averages hide intermittent slowness. Plot `p50` alongside `p99` per `service_name` using `histogram_quantile`."
- "Multiple services will show elevated p99 because callers wait on callees. Follow the call graph down to the deepest service whose p99 jumped."
- "Split that service's p99 by `http_route` and compare against its p50—is every request on that route slow, or only a slice of them?"
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the problem start? (to the minute)
    tolerance_s: 60
    hint: "Plot p99 with a `1m` rate window and find the exact minute the line breaks out of its normal baseline band."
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
    explanation: "`storefront` and `checkout` both show elevated p99, but only because they block synchronously waiting on `inventory`. In a call chain, latency always bubbles up—the root cause is the deepest service whose own latency jumped."
    hint: "Upstream callers inherit downstream latency. Trace the call graph down to the leaf service where the delay actually originates."
  - id: mechanism
    prompt: What is happening?
    options:
    - id: one-path
      label: 'One code path is slow: reserving one product, so only orders containing it are affected'
    - id: all-slow
      label: Inventory got uniformly slower
    - id: errors
      label: Inventory is failing and requests are retried
    - id: traffic
      label: There's simply more traffic
    answer: one-path
    explanation: "Only reservations for a single slow SKU (`TEL-001`, +1.2 s) are delayed. Because most orders do not include that SKU, the average and p50 barely move while p99 shoots up. On-call takeaway: never trust mean latency when users report 'sometimes it hangs'—always compare p50 against p99 and slice by route."
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows *which inventory route* has the bad tail.
    must_include:
    - histogram_quantile
    expect:
      top:
        http_route: /reserve
      value:
        gt: 0.5
    hint: Compute p99 per `http_route` for inventory over a short rate window, and keep `le` in the `sum by`.
    placeholder: histogram_quantile(0.99, sum by (le, http_route) (rate(...{service_name="inventory"}[5m])))
    explanation: "Computing `histogram_quantile(0.99, ...)` grouped by `(le, http_route)` isolates `/reserve` as the only affected path on `inventory`—exact, reproducible evidence for the incident write-up."
    must_match:
    - pattern: histogram_quantile\s*\(\s*0?\.9
      message: A tail shows at p90 or above (0.9, 0.95, 0.99); the median hides it.
    - pattern: \b(rate|increase|irate)\s*\(
      message: These are counters; take their `rate()` over a short window first, or the result is a total since each process started.
    - pattern: \[\s*(\d+s|[1-9]m)\s*\]
      message: 'Use a rate window under 10m: a longer one averages the incident away (and with no window there is no rate).'
---

**#support, 10:42**: *"Several customers say the checkout button spins for ages, then works. Not everyone. Can someone look?"*

The on-call engineer glances at the average latency panel—completely flat. Error rates are flat too. That does not mean the shop is healthy; it means the standard overview graph is hiding the pain.

## Your mission

Investigate this incident using **metrics only** (Grafana dashboards, Explore, and MetricsQL). Logs and traces are off-limits—just like real incidents where traces are sampled away or log search is lagging behind.

1. Press **Start incident**. The shop runs healthy at first, then something changes partway through the 15-minute window.
2. Determine **when** the problem began (to the minute), **which service** is the true root cause, and **what mechanism** explains the symptoms.
3. Write a MetricsQL query that proves your finding.

## How to investigate this symptom

"Some requests hang, most are fine, average is flat" is a classic signal-hiding pattern. Work through it methodically:

- **Ditch the average:** mean latency smooths over slow outliers when most requests are fast. Compare **p50 (median)** against **p95 and p99** per `service_name` using `histogram_quantile`. If p50 stays flat while p99 jumps, you are looking at a tail problem rather than a global slowdown.
- **Separate symptom from cause:** in a synchronous call graph, if a downstream dependency slows down, every caller above it slows down too. When multiple services show a p99 spike at the exact same timestamp, walk *down* the call graph to find the deepest service whose own duration jumped.
- **Slice by dimension:** once you have the right service, split its latency by `http_route`. Did the whole service degrade, or only one endpoint?
- **Pinpoint onset time:** wide rate windows (`[5m]`, `[15m]`) smear step changes into gentle ramps. Switch to a **`[1m]` rate window** to spot the exact minute the metric leaves its normal band.

> [!TIP]
> Start broad (RED signals per service), then narrow one dimension at a time. Always ask *"what changed?"* before guessing *"what's broken?"*. Try investigating without the hints below first—each hint narrows the search further.

