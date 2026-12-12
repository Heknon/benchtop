---
title: The RED method
summary: 'Rate, Errors and Duration for one service in one query: the three numbers that describe any request-driven service.'
kind: query
minutes: 10
concepts: [RED method, request rate, error ratio, latency percentile, label_set, union]
assumes: [rate() on counters, sum by, histogram_quantile, Error ratios]
sources:
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools: ['victoriametrics:explore']
query:
  backend: victoriametrics
  language: metricsql
  range_s: 900
  examples:
  - {label: 'Rate: requests per second', query: 'sum(rate(http_server_request_duration_seconds_count{service_name="checkout"}[5m]))'}
  - {label: 'Errors: 5xx share', query: 'sum(rate(http_server_request_duration_seconds_count{service_name="checkout", http_response_status_code=~"5.."}[5m]))
      / sum(rate(http_server_request_duration_seconds_count{service_name="checkout"}[5m]))'}
  - {label: 'Duration: p95', query: 'histogram_quantile(0.95, sum by (le) (rate(http_server_request_duration_seconds_bucket{service_name="checkout"}[5m])))'}
  - {label: RED per route, query: 'sum by (http_route) (rate(http_server_request_duration_seconds_count{service_name="checkout"}[5m]))'}
checks:
- id: shape
  type: query
  title: Three rows, `rate`, `errors` and `duration_p95`, built from rates and a histogram
  must_include: [rate(, 5.., histogram_quantile, _bucket]
  expect:
    rows: {min: 2, max: 3}
    columns: [signal, value]
  mistakes:
  - {pattern: 'status_code\s*=~?\s*"(2\.\.|[23]\d\d|\(2)', message: 'Divide the errors by all requests, not only the successful
      ones: errors / (errors + successes) is the error ratio.'}
  - {pattern: '(max|min|avg|sum|quantile)\s*(by\s*\([^)]*\)\s*)?\(\s*histogram_quantile', message: 'Aggregate the buckets
      first (`sum by (le, …)`), then take `histogram_quantile`. Percentiles can''t be combined with max, avg or sum afterwards.'}
- id: answer
  type: query
  title: 'RED for `checkout`: requests/s, 5xx ratio and p95 latency'
  reference: |-
    union(
      label_set(sum(rate(http_server_request_duration_seconds_count{service_name="checkout"}[5m])), "signal", "rate"),
      label_set(sum(rate(http_server_request_duration_seconds_count{service_name="checkout", http_response_status_code=~"5.."}[5m])) / sum(rate(http_server_request_duration_seconds_count{service_name="checkout"}[5m])), "signal", "errors"),
      label_set(histogram_quantile(0.95, sum by (le) (rate(http_server_request_duration_seconds_bucket{service_name="checkout"}[5m]))), "signal", "duration_p95")
    )
  tolerance: 0.05
  hint: Rate needs `rate(...[5m])`; errors are 5xx divided by all requests; duration is `histogram_quantile(0.95, ...)` over
    `_bucket`, not the average.
  success: 'That''s checkout''s RED: a few requests per second, a couple of percent failing, and a p95 of a couple of hundred milliseconds (checkout waits for inventory and payments).'
hints:
  - "For `rate`: a raw `_count` series is a monotonically increasing total since pod start. Wrap it in `rate(...[5m])` inside `sum(...)`."
  - "For `errors`: a raw error rate moves up and down with traffic volume. Divide the 5xx `rate(...[5m])` by the total request `rate(...[5m])` (all status codes, not just 2xx) to get a 0–1 ratio."
  - "For `duration_p95`: replace `_sum / _count` (the average) with `histogram_quantile(0.95, ...)` over `sum by (le) (rate(..._bucket[5m]))`."
---

When an incident starts, opening a 40-panel dashboard full of JVM heap graphs and goroutine counts slows you down. Your callers don't care about internal thread pools—they care whether their requests are arriving, succeeding, and finishing fast.

Tom Wilkie distilled that outside-in perspective into the **RED method** for any request-driven service: **Rate**, **Errors**, and **Duration**. Best of all, you get all three from a single auto-instrumented HTTP histogram (`http.server.request.duration`), which means one standard dashboard works across every service in your fleet.

## One histogram, all three RED signals

```text
http_server_request_duration_seconds (histogram)
  ├── _count ──> sum(rate(...[5m]))                              ──> RATE (req/s)
  ├── _count ──> sum(rate(...5xx...[5m])) / sum(rate(...[5m]))   ──> ERRORS (0..1 ratio)
  └── _bucket ─> histogram_quantile(0.95, sum by (le) (rate(...))) ─> DURATION (p95 seconds)
```

| Signal | What it tells you | Failure mode it catches first |
| --- | --- | --- |
| **Rate** | Requests per second arriving | Upstream outage, DNS/routing drop, retry storm |
| **Errors** | Share of requests returning 5xx | Bad deploy, broken downstream dependency |
| **Duration** | Tail latency (p95 / p99) | Slow queries, lock contention, resource saturation |

## Why averages lie about duration

Never use `_sum / _count` (the mean) for service latency. Suppose 95 requests finish in **20 ms** and 5 requests stall for **3,000 ms**:

- **Average:** `(95 × 20 + 5 × 3000) / 100 = 169 ms` — looks completely fine, and represents *zero* real users.
- **p95:** jumps straight toward **3,000 ms**, immediately surfacing the 1-in-20 users staring at a spinner.

Here is how the three expressions look for a different service (`payments`):

```metricsql
# Parallel example for `payments`
rate:   sum(rate(http_server_request_duration_seconds_count{service_name="payments"}[5m]))
errors: sum(rate(http_server_request_duration_seconds_count{service_name="payments", http_response_status_code=~"5.."}[5m]))
        / sum(rate(http_server_request_duration_seconds_count{service_name="payments"}[5m]))
p95:    histogram_quantile(0.95, sum by (le) (rate(http_server_request_duration_seconds_bucket{service_name="payments"}[5m])))
```

> [!WARNING]
> **Three classic MetricsQL traps:**
> 1. **Dividing errors by 2xx instead of all requests.** Error ratio is `5xx / total` (`errors / (errors + successes)`), never `5xx / 2xx`.
> 2. **Aggregating after `histogram_quantile`.** You cannot `avg()` or `max()` percentiles across pods. Always `sum by (le)` on the `_bucket` rates *first*, then call `histogram_quantile`.
> 3. **Using raw `_count` without `rate()`.** A raw counter only tells you total requests since the container last restarted.

> [!TIP]
> RED is for **request-driven services** (APIs, RPC servers, gateways). For underlying **resources** (CPU, disks, connection pools, queues), use the **USE method** in the next lesson.

## Try it

The editor starts with a single `union(...)` query that uses `label_set` to return three rows—`rate`, `errors`, and `duration_p95`—for `checkout`. Each row has one intentional bug:

1. `rate` reads the raw counter instead of a 5-minute rate.
2. `errors` returns raw 5xx/s instead of a ratio of all requests.
3. `duration_p95` computes the mean (`_sum / _count`) instead of the 95th percentile from `_bucket`.

**What to look for:** When fixed, the query returns three rows (`signal`, `value`) for `checkout`: a few requests per second, a small 5xx ratio (a couple of percent, between `0` and `1`), and a p95 latency of a few hundred milliseconds.

