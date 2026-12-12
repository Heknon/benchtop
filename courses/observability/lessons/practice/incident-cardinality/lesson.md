---
title: The metrics bill doubled
summary: Dashboards are slow and the metrics bill jumped overnight. Nothing is down.
kind: incident
minutes: 12
concepts:
- investigation
- metrics
assumes:
- MetricsQL basics
- RED method
sources:
  - "scenarios/shop/app.py#start_checkout"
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
    load: 6
  - at:
      min: 150
      max: 420
    fault: true
    set:
      storefront:
        label_user_id: true
hints:
- "Use a meta-query to count active series per metric name—for example, `count by (__name__) ({__name__=~\"shop_.*\"})`—and see which metric stands out."
- "Query that exploding metric directly in Explore and inspect the labels on individual series. Which label has a different value on almost every series?"
- "Read the `service_name` label on those series to identify which service is emitting the runaway metric."
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the problem start? (to the minute)
    tolerance_s: 60
    hint: "Plot `count(<the exploding metric>)` as a time series and mark the exact minute the series count starts climbing above its flat baseline."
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
    answer: storefront
    explanation: "Every exploding series carries `service_name=\"storefront\"`. Even though `checkout` and `payments` sit downstream, `storefront` is the service emitting the high-cardinality metric."
    hint: "Check the `service_name` label attached to the metric whose series count is exploding."
  - id: mechanism
    prompt: What is happening?
    options:
    - id: label
      label: A user id was added as a metric attribute, creating a series per user
    - id: traffic
      label: More traffic means more series
    - id: scrape
      label: Metrics are exported more often
    - id: histogram
      label: A new histogram with many buckets
    answer: label
    explanation: "`storefront` added a user ID label to `shop_checkouts_total`. Because active series count is the Cartesian product of all label cardinalities, attaching an unbounded identifier creates a brand-new time series for every unique user—doubling storage costs and slowing down queries. On-call takeaway: never put unbounded IDs (user IDs, order IDs, request IDs, IPs) into metric labels; keep high-cardinality fields in logs or traces."
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that returns how many time series `shop_checkouts_total` has now.
    must_include:
    - count
    expect:
      value:
        gt: 40
    hint: '`count(...)` over the metric name counts its series.'
    placeholder: count(shop_checkouts_total)
    explanation: "`count(shop_checkouts_total)` measures the exact active series count right now (dozens to hundreds instead of a small fixed handful), giving the platform team concrete proof of the cardinality leak."
    must_match:
    - pattern: \bcount\s*\(\s*shop_checkouts_total\b
      message: 'Count the series of `shop_checkouts_total` itself: `count(<metric>)`.'
    mistakes:
    - pattern: count_over_time
      message: '`count_over_time` counts samples over time, not series.'
    - pattern: __name__
      message: That counts series across many metrics. The question is about `shop_checkouts_total` only.
---

**#platform, 08:55**: *"Our metrics backend ingests way more series since yesterday's deploy, and Grafana is crawling. Which team did this?"*

Nothing in the shop is down—customers are checking out normally. This time, your observability stack itself is the victim, and the platform team needs to know *which service* and *which metric* blew up before the billing alarm turns into an OOM on the metrics backend.

## Your mission

Investigate this incident using **metrics only** (Grafana dashboards, Explore, and MetricsQL). Logs and traces are off-limits.

1. Press **Start incident**. Series counts stay flat at first, then something changes partway through the 15-minute window.
2. Find **when** the series explosion started (to the minute), **which service** owns the offending metric, and **what mechanism** is creating the extra series.
3. Write a MetricsQL query that counts the active series of the runaway metric.

## How to investigate a cardinality explosion

First, keep one rule in mind: **more traffic does not create more time series** on its own. A time series is uniquely defined by its metric name plus its exact set of label key/value pairs. Scraping faster adds more *samples* to existing series; only **new label combinations** create new *series*.

Use MetricsQL meta-queries to hunt down the culprit:

- **Rank metrics by series count:** run `count by (__name__) (...)` across metric prefixes (e.g., `{__name__=~"http_.*"}`, `{__name__=~"shop_.*"}`, `{__name__=~"process_.*"}`) and watch which metric's series count is climbing over time instead of staying flat.
- **Inspect the raw label set:** once you spot the growing metric, query it directly in Grafana Explore and read the labels on a few returned series. Look for a label whose value is unbounded or unique per entity—and note the `service_name` label that identifies the owning team.
- **Pinpoint onset time:** plot `count(<metric_name>)` as a graph over the 15-minute window. Because `count()` reads active series directly (no rate window needed), you can spot the exact minute the flat line turns into an upward ramp.

> [!TIP]
> Be careful not to confuse `count(metric)` (number of distinct active time series right now) with `count_over_time(metric[5m])` (number of samples scraped per series in 5 minutes). Try investigating before opening the hints below.

