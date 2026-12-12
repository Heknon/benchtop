---
title: Latency percentiles
summary: Estimate p95 latency per service from histogram buckets with histogram_quantile.
kind: query
minutes: 7
concepts: [histogram, buckets, le, histogram_quantile, percentile]
assumes: [rate() on counters, sum by]
sources:
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
query:
  backend: victoriametrics
  language: metricsql
  range_s: 900
  examples:
  - {label: Bucket rates for storefront, query: 'sum by (le) (rate(http_server_request_duration_seconds_bucket{service_name="storefront"}[5m]))'}
  - {label: Median for the whole shop, query: 'histogram_quantile(0.5, sum by (le) (rate(http_server_request_duration_seconds_bucket[5m])))'}
  - {label: Average (not a percentile), query: 'sum by (service_name) (rate(http_server_request_duration_seconds_sum[5m]))
      / sum by (service_name) (rate(http_server_request_duration_seconds_count[5m]))'}
checks:
- id: shape
  type: query
  title: Use `histogram_quantile` over `rate(..._bucket)` and keep `le`
  must_include: [histogram_quantile, _bucket, le]
  expect:
    rows: {min: 2}
    columns: [service_name, value]
  success: Right shape.
  must_match:
  - {pattern: \b(rate|increase)\(, message: 'Turn the cumulative buckets into a recent window with `rate(...[5m])` (or `increase`).'}
  mistakes:
  - {pattern: '(max|min|avg|sum|quantile)\s*(by\s*\([^)]*\)\s*)?\(\s*histogram_quantile', message: 'Aggregate the buckets
      first (`sum by (le, …)`), then take `histogram_quantile`. Percentiles can''t be combined with max, avg or sum afterwards.'}
- {id: answer, type: query, title: p95 server latency for each service, reference: 'histogram_quantile(0.95, sum by (le, service_name)
    (rate(http_server_request_duration_seconds_bucket[5m])))', tolerance: 0.05, hint: 'Use 0.95, and aggregate the bucket
    rates with `sum by (le, service_name)` inside `histogram_quantile`.', success: That's p95 in seconds. 95% of requests
    to each service were faster than this.}
hints:
  - 'Percentiles in `histogram_quantile` are written as fractions between `0.0` and `1.0`, so p95 is `0.95`.'
  - 'The starter computes p95 on every raw series separately. Aggregate the `rate(..._bucket[5m])` with `sum by (...)` *inside* `histogram_quantile` so routes, status codes, and instances merge.'
  - 'Your `by (...)` clause must keep *both* `le` (required by `histogram_quantile`) and `service_name` (one result per service).'
---

Averages lie about latency. If 99 requests finish in 10 ms and 1 stalls for 10 seconds, the average is ~110 ms — a number that describes nobody's experience. Worse, you cannot average pre-computed percentiles across pods (`avg(p95)` is mathematically invalid).

Prometheus-style histograms solve both problems by counting requests into **cumulative buckets** labeled with `le` ("less than or equal to"), then estimating percentiles at query time:

```text
Cumulative bucket rates for one service (total = 100 req/s):
  le="0.05"  (<=  50 ms) :  40 req/s  ( 40%)
  le="0.1"   (<= 100 ms) :  88 req/s  ( 88%)
  le="0.25"  (<= 250 ms) :  97 req/s  ( 97%)  <-- 95% lands here; interpolates between 0.1s and 0.25s
  le="+Inf"  (all reqs)  : 100 req/s  (100%)
```

## Reading `histogram_quantile` inside out

Here is how you estimate the **p90 order value per user tier** from the shop's `shop_order_value_USD_bucket` histogram:

```promql
histogram_quantile(0.90,
  sum by (le, app_user_tier) (
    rate(shop_order_value_USD_bucket[5m])
  )
)
```

Read it from the inside out:

1. **`rate(..._bucket[5m])`**: converts each cumulative bucket counter into a recent per-second rate, so you measure the last 5 minutes instead of everything since boot.
2. **`sum by (le, app_user_tier)`**: merges all other labels (instances, routes, status codes) while keeping `le` intact and producing one bucket distribution per `app_user_tier`.
3. **`histogram_quantile(0.90, ...)`**: finds the bucket containing the 90th percentile for each tier and linearly interpolates inside it.

## Common traps

- **Dropping `le` from `sum by (...)`.** If you write `sum by (service_name)` without `le`, VictoriaMetrics adds all buckets together into one number. The query still runs without an error, but `histogram_quantile` loses the bucket boundaries and returns `NaN` or garbage.
- **Aggregating *outside* `histogram_quantile`.** Never wrap `histogram_quantile(...)` in `avg()`, `max()`, or `sum()`. Always sum the bucket rates *first*, then call `histogram_quantile` once at the very outside.
- **Passing `95` instead of `0.95`.** The first argument is a quantile from `0.0` to `1.0`.

> [!WARNING]
> Always keep `le` in the `by (...)` clause right inside `histogram_quantile`. Drop it and the math silently breaks.

> [!NOTE]
> `histogram_quantile` is an **estimate** bounded by your bucket edges. The OpenTelemetry SDK's default HTTP duration buckets are `5, 10, 25, 50, 75, 100, 250, 500, 750 ms` and `1, 2.5, 5, 7.5, 10 s`. A reported p95 of `0.083 s` means "somewhere in the 75–100 ms bucket, linearly interpolated to 83 ms."

## Try it

Return the **p95** server-side request latency **per service** over the last 5 minutes.

### What to look for

You should get one row per `service_name` with a value in seconds (typically small fractions like `0.05`–`0.25` s under normal load). That number means 95% of requests to that service completed faster than it.
