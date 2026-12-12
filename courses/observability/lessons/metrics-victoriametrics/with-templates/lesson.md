---
title: WITH templates
summary: Use MetricsQL's WITH expressions to write a ratio once instead of repeating it, on the shop's order-value histogram.
kind: query
minutes: 6
concepts: [MetricsQL, WITH templates, average from histogram, histogram_share]
assumes: [rate() on counters, sum by, ratios]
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
  - {label: Shared label filter, query: 'WITH (f = {service_name="checkout"}) sum(rate(http_server_request_duration_seconds_count{f}[5m]))'}
  - {label: Share of requests under 100 ms, query: 'histogram_share(0.1, sum by (le, service_name) (rate(http_server_request_duration_seconds_bucket[5m])))'}
  - {label: Order value p90, query: 'histogram_quantile(0.9, sum by (le) (rate(shop_order_value_USD_bucket[5m])))'}
checks:
- id: uses-with
  type: query
  title: Use a `WITH` template
  must_include: [WITH (, rate(]
  expect:
    rows: {min: 1}
    columns: [app_user_tier, value]
  success: Defined once, used twice.
- {id: answer, type: query, title: Average order value per user tier, reference: 'sum by (app_user_tier) (rate(shop_order_value_USD_sum[5m]))
    / sum by (app_user_tier) (rate(shop_order_value_USD_count[5m]))', tolerance: 0.05, hint: 'Average = rate of `_sum` divided
    by rate of `_count`, both `sum by (app_user_tier)` over `[5m]`.', success: 'Dollars per order, per tier. Gold members
    get 10% off, but it''s a small sample, so don''t read too much into the gap.'}
hints:
  - 'The average of a histogram over a window is the rate of its `_sum` series divided by the rate of its `_count` series.'
  - 'The starter already defines `r(m) = sum by (app_user_tier) (rate(m[5m]))` and calls it on `shop_order_value_USD_sum`.'
  - 'Divide `r(shop_order_value_USD_sum)` by a second call to `r(...)` passing `shop_order_value_USD_count`.'
---

Look back at the error ratio query you just wrote: the exact same `sum by (...) (rate(...[5m]))` wrapper appeared on both sides of `/`. In production dashboards and alert rules, the same filter, aggregation, and window often get copy-pasted four or five times. Update `[5m]` to `[15m]` in one place, forget the other, and your ratio quietly goes wrong with no error message.

MetricsQL — VictoriaMetrics' superset of PromQL — solves this with **`WITH` templates**, which let you name expressions, functions, and label filters once and reuse them.

## How `WITH` expansion works

Here is how you compute **average HTTP request duration per service** without repeating the aggregation or window:

```promql
WITH (
  by_svc(m) = sum by (service_name) (rate(m[5m]))
)
by_svc(http_server_request_duration_seconds_sum)
/
by_svc(http_server_request_duration_seconds_count)
```

VictoriaMetrics expands `WITH` templates mechanically before evaluating the query — it's pure macro substitution, so the result is byte-for-byte identical to writing both sides out by hand:

```text
by_svc(X)  ──expands to──▶  sum by (service_name) (rate(X[5m]))
```

You can also factor out shared label filters and define multiple comma-separated templates in one `WITH (...)` block:

```promql
WITH (
  lab = {deployment_environment_name="lab"},
  rps(m) = sum by (service_name) (rate(m[5m]))
)
rps(http_server_request_duration_seconds_count{lab})
```

## Exact averages from a histogram

Every histogram exposes `_sum` (total of all observed values) and `_count` (number of observations). Dividing their rates gives the **exact arithmetic mean** over the window — unlike `histogram_quantile()`, which interpolates across bucket edges.

For `shop_order_value_USD`, emitted by `checkout` on every completed order, `rate(_sum)` is dollars per second and `rate(_count)` is orders per second. Their ratio is **dollars per order** (average order value).

### Common traps

- **Template scope.** A `WITH (...)` block only applies to the single expression immediately following its closing `)`. Separate multiple definitions inside `WITH (...)` with commas, and don't put a trailing comma before `)`.
- **Dialect portability.** Standard Prometheus does not support `WITH`.

> [!WARNING]
> `WITH`, `histogram_share`, `topk_avg`, and similar helpers are **MetricsQL-only**. A plain Prometheus server or `promtool` rule validator will reject them.

## Try it

Finish the starter query to return the **average order value per `app_user_tier`** over the last 5 minutes, reusing the `WITH` template.

### What to look for

You should see one row per user tier (such as `gold` and `standard`) with values in USD representing the mean order size for each tier.
