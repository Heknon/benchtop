---
title: SLIs and SLOs
summary: Turn "the storefront is fast and available" into two ratios of good events to all events, and set targets for them.
kind: query
minutes: 10
concepts: [SLI, SLO, availability, latency SLI, histogram buckets, good events / valid events]
assumes: [rate() on counters, Histogram buckets and le, Error ratios]
sources:
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools: ['victoriametrics:explore']
query:
  backend: victoriametrics
  language: metricsql
  range_s: 3600
  examples:
  - {label: Availability SLI (storefront), query: 'sum(rate(http_server_request_duration_seconds_count{service_name="storefront",
      http_response_status_code!~"5.."}[5m])) / sum(rate(http_server_request_duration_seconds_count{service_name="storefront"}[5m]))'}
  - {label: Storefront buckets, query: 'sum by (le) (rate(http_server_request_duration_seconds_bucket{service_name="storefront"}[5m]))'}
  - {label: 'p95, for comparison', query: 'histogram_quantile(0.95, sum by (le) (rate(http_server_request_duration_seconds_bucket{service_name="storefront"}[5m])))'}
checks:
- id: shape
  type: query
  title: Divide the rate of the `le="0.25"` bucket by the rate of all requests
  must_include: [le="0.25", _bucket, rate(, /]
  expect: {rows: 1}
  must_match:
  - {pattern: _count|le\s*=\s*"\+Inf", message: 'Divide by all requests: the `_count` series (or the `le="+Inf"` bucket).'}
  - {pattern: service_name\s*=\s*"storefront", message: 'The SLO is for storefront: filter both sides on `service_name="storefront"`.'}
  - {pattern: '\[\s*5m\s*\]', message: 'The SLI is measured over the last 5 minutes: use `[5m]` on both sides.'}
  mistakes:
  - {pattern: '_bucket\{[^}]*status_code', message: 'Every request counts toward the SLI denominator and numerator alike:
      don''t drop failed ones from the fast-request count.'}
- {id: answer, type: query, title: 'Latency SLI: share of storefront requests faster than 250 ms', reference: 'sum(rate(http_server_request_duration_seconds_bucket{service_name="storefront",
    le="0.25"}[5m])) / sum(rate(http_server_request_duration_seconds_count{service_name="storefront"}[5m]))', tolerance: 0.02,
  hint: 'Select the single bucket with `le="0.25"` in the numerator, and sum over all routes on both sides so you get one
    number.', success: 'A number between 0 and 1: the fraction of requests that were fast enough. Compare it with an SLO of
    0.95.'}
hints:
  - "The starter sums *every* `le` bucket in the numerator, which double-counts every request across higher buckets and yields a number way above 1."
  - "Prometheus/OTel histogram buckets are cumulative: filtering the numerator to `le=\"0.25\"` already gives all requests that completed in 250 ms or less."
  - "Keep `service_name=\"storefront\"` and `[5m]` on both sides, and wrap both numerator (`_bucket` with `le=\"0.25\"`) and denominator (`_count`) in `sum(...)` without `by (...)` so the query returns one row."
---

Saying "the storefront should be fast and reliable" is useless when product wants to ship a risky migration and SRE wants a freeze. Without a shared number, reliability debates turn into politics—and teams that chase "100% uptime" end up paralyzed, spending massive engineering effort to beat the reliability of their users' own Wi-Fi.

**SLIs** (Service Level Indicators) and **SLOs** (Service Level Objectives) turn reliability into a concrete contract:

```text
  SLI (what actually happened)  =  good events / valid events          (0.0 to 1.0)
  SLO (the target over a window) =  e.g., SLI >= 0.99 over 30 days
  Error budget (room to ship)    =  1 - SLO  (= 1% of events may be bad)
```

Writing an SLI as a **ratio of good events to valid events** scales cleanly from 5 req/s to 500,000 req/s and feeds straight into error-budget math in the next lesson.

## What different "nines" actually buy you (30-day window)

| SLO target | Error budget | Allowed 100% downtime / 30 days | Typical cost |
| --- | --- | --- | --- |
| **99%** ("two nines") | 1% | **7.2 hours** | Single-region, standard deploys |
| **99.9%** ("three nines") | 0.1% | **43.2 minutes** | Automated failover, fast rollbacks |
| **99.99%** ("four nines") | 0.01% | **4.32 minutes** | Multi-region active-active, heavy ops |

Every extra nine is roughly an order of magnitude more expensive. Set the target to the lowest level that keeps users happy—never 100%.

## Turning metrics into SLIs

**Availability SLI** counts non-5xx responses as good (4xx means the client sent a bad request, not that the server failed—document that choice in the SLO):

```metricsql
# Parallel example: availability SLI for `checkout`
sum(rate(http_server_request_duration_seconds_count{service_name="checkout", http_response_status_code!~"5.."}[5m]))
  /
sum(rate(http_server_request_duration_seconds_count{service_name="checkout"}[5m]))
```

**Latency SLI** counts requests that finished within a chosen threshold as good. Because Prometheus/OpenTelemetry histogram buckets are **cumulative**, a single `le` bucket already counts every request at or below that latency. For a 500 ms threshold on `checkout`:

```metricsql
# Parallel example: 500 ms latency SLI for `checkout`
sum(rate(http_server_request_duration_seconds_bucket{service_name="checkout", le="0.5"}[5m]))
  /
sum(rate(http_server_request_duration_seconds_count{service_name="checkout"}[5m]))
```

> [!WARNING]
> **Why `p95 < 250 ms` is NOT an SLI:** Percentiles cannot be summed or averaged across time windows (the average of daily p95s is not the monthly p95), so you cannot compute a 30-day error budget from them. By contrast, "95% of requests under 250 ms" counts good events—you can sum good and valid events over any window.

> [!TIP]
> Pick a latency threshold that matches an existing histogram bucket boundary (`le="0.25"`, `le="0.5"`, `le="1"`). Histograms only count exact crossings at their configured `le` boundaries.

## Try it

The starter query attempts to compute the **250 ms latency SLI** for `storefront` over the last 5 minutes, but it sums across *all* histogram buckets—producing a ratio far greater than 1. Fix the selector so it counts only requests taking 250 ms or less (`le="0.25"`).

**What to look for:** One single row whose value sits between `0` and `1` (the fraction of `storefront` requests answered within 250 ms), ready to compare against a target like `0.95`.

