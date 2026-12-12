---
title: Aggregating with sum by
summary: Collapse many series into the few you care about with sum by, and rank them with topk.
kind: query
minutes: 6
concepts: [aggregation, sum by, without, topk]
assumes: [rate() on counters]
sources:
  - "scenarios/shop/app.py:238"
  - "scenarios/shop/app.py:339"
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
query:
  backend: victoriametrics
  language: metricsql
  range_s: 900
  examples:
  - {label: Total shop traffic, query: 'sum(rate(http_server_request_duration_seconds_count[5m]))'}
  - {label: Checkouts by outcome, query: 'sum by (outcome) (rate(shop_checkouts_total[5m]))'}
  - {label: Two lowest-stock products, query: 'bottomk(2, sum by (app_product_sku) (inventory_stock))'}
checks:
- id: uses-sum-by
  type: query
  title: Aggregate with `sum by (service_name)`
  must_include: [sum, service_name, rate(]
  expect:
    rows: {min: 2}
    columns: [service_name, value]
  success: One row per service.
  mistakes:
  - {pattern: status_code, message: 'Total traffic includes failed requests too: don''t filter on the status code.'}
- {id: answer, type: query, title: Requests per second for each service, reference: 'sum by (service_name) (rate(http_server_request_duration_seconds_count[5m]))',
  tolerance: 0.05, hint: 'Rate first, then sum: `sum by (service_name) (rate(...[5m]))`. Don''t filter anything out.', success: 'storefront
    and inventory get twice the traffic of checkout and payments. Can you see why from the routes?'}
hints:
  - 'Wrap your `rate(...)` expression in `sum by (label) (...)` to keep only `label` and add up everything else.'
  - 'Always put `rate()` *inside* `sum by (...)` — never `rate(sum(...))`. And do not filter on status codes: total traffic includes errors too.'
  - 'Keep `service_name` in the `by (...)` clause around the starter `rate(http_server_request_duration_seconds_count[5m])`.'
---

Run `rate(http_server_request_duration_seconds_count[5m])` and you'll get a separate line for every combination of service, route, HTTP method, status code, and process instance — dozens of series for a four-service shop. When you just want to know "how much traffic is each service handling?", you need to collapse those extra labels with an **aggregation**.

## How `sum by` collapses series

Here is how `sum by (outcome)` transforms four checkout series into two:

```text
Step 1: rate(shop_checkouts_total[5m])
  {outcome="ok",     app_user_tier="gold",     service_instance_id="a1"}  ->  0.40/s
  {outcome="ok",     app_user_tier="standard", service_instance_id="a1"}  ->  1.10/s
  {outcome="failed", app_user_tier="gold",     service_instance_id="a1"}  ->  0.02/s
  {outcome="failed", app_user_tier="standard", service_instance_id="a1"}  ->  0.05/s

Step 2: sum by (outcome) (rate(shop_checkouts_total[5m]))
  {outcome="ok"}      ->  1.50/s
  {outcome="failed"}  ->  0.07/s
```

Every label *not* listed in `by (...)` is summed away. You have two ways to control which labels survive:

- **`sum by (a, b)`** (allowlist): keep *only* `a` and `b`, drop everything else. Safest when you know the exact grouping you want.
- **`sum without (service_instance_id)`** (blocklist): drop *only* the listed labels, keep everything else. Handy when you want to merge replicas while preserving all routes and status codes.

`avg`, `min`, `max`, and `count` all use the exact same `by` / `without` syntax.

## Always `rate()` first, then `sum()`

Order is non-negotiable: **rate goes inside sum**.

Suppose instance A has a counter at `500` and instance B is at `100` (sum: `600`). If instance A restarts, its counter resets to `0` and the raw sum drops from `600` to `100`. A `rate()` on the outside can no longer tell which individual counter reset — it miscalculates the delta and produces a spike or dip. Computing `rate()` on each raw series *first* handles every restart cleanly, and summing per-second rates afterwards is just addition.

> [!WARNING]
> `rate(sum(...))` is invalid in PromQL and breaks counter-reset handling even where a dialect allows subqueries. Always write `sum by (...) (rate(...[5m]))`.

## Ranking with `topk` and `bottomk`

When an aggregation still returns too many series (for example, hundreds of routes or product SKUs), keep only the extremes:

```promql
bottomk(2, sum by (app_product_sku) (inventory_stock))
```

> [!TIP]
> On a time-series chart, `topk(3, ...)` is evaluated independently at every timestamp, so lines can flicker in and out as rankings change. MetricsQL's `topk_avg(3, ...)` ranks by the average across the whole chart range, which is much easier to read.

## Try it

Return requests per second for **each service**, one row per `service_name`, over a 5-minute window. Include all requests (do not filter out error status codes).

### What to look for

You should see four rows — one each for `storefront`, `inventory`, `checkout`, and `payments`. Notice that `storefront` and `inventory` carry roughly twice the request rate of `checkout` and `payments` because browsing hits them even when shoppers don't check out.
