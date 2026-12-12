---
title: Which function for which metric?
summary: Recognise counters, gauges and histograms by their names, and pick the right function for each.
kind: quiz
minutes: 4
concepts: [counter, gauge, UpDownCounter, histogram buckets]
assumes: [rate() on counters]
sources:
  - "scenarios/shop/app.py:238"
  - "scenarios/shop/app.py:339"
  - "scenarios/shop/app.py:349"
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools: ["victoriametrics:explore", "victoriametrics:vmui"]
quiz:
  questions:
    - id: stock
      prompt: "`inventory_stock` comes from an observable **gauge**. Which query makes sense for a graph of stock per product?"
      options:
        - {id: rate, label: "rate(inventory_stock[5m])"}
        - {id: raw, label: "sum by (app_product_sku) (inventory_stock)"}
        - {id: increase, label: "increase(inventory_stock[1h])"}
        - {id: quantile, label: "histogram_quantile(0.9, inventory_stock)"}
      answer: raw
      explanation: A gauge is already the current value, so you graph it as is (or aggregate it). rate() and increase() assume a counter that only goes up; on a gauge that falls when stock is reserved, they treat every drop as a counter reset and return nonsense.
      hint: Stock goes up and down. Which functions assume a value that only goes up?
    - id: reserved
      prompt: "The shop records `inventory.reserved` with an **UpDownCounter**. Look it up in Explore. Under which name is it stored?"
      options:
        - {id: total, label: "inventory_reserved_total"}
        - {id: plain, label: "inventory_reserved"}
        - {id: items, label: "inventory_reserved_items_total"}
      answer: plain
      explanation: "An UpDownCounter can go down, so it is not a monotonic counter and gets no `_total` suffix: it's stored like a gauge. Treat it like one (no rate())."
      hint: Only monotonic counters get the `_total` suffix.
    - id: histogram
      prompt: "`http.server.request.duration` is a histogram. Which series does it produce in VictoriaMetrics?"
      multiple: true
      options:
        - {id: bucket, label: "http_server_request_duration_seconds_bucket"}
        - {id: count, label: "http_server_request_duration_seconds_count"}
        - {id: sum, label: "http_server_request_duration_seconds_sum"}
        - {id: p95, label: "http_server_request_duration_seconds_p95"}
      answer: [bucket, count, sum]
      explanation: "A histogram is a set of counters: one per bucket (with an `le` label, \"less than or equal\"), plus the total count and the sum of all observed values. Percentiles are computed at query time, never stored."
      hint: Percentiles aren't stored. They're estimated from something else.
    - id: buckets
      prompt: "How many `le` buckets (including `+Inf`) does `shop_order_value_USD_bucket` have for one series? Try `count by (le) (shop_order_value_USD_bucket)`."
      input: text
      answer: "8"
      explanation: "The checkout service sets explicit boundaries 5, 10, 25, 50, 100, 250 and 500 USD. Seven boundaries plus `+Inf` make eight buckets."
      hint: Count the distinct values of the `le` label. Don't forget `+Inf`.
    - id: count-rate
      prompt: "Which query gives requests per second, using only the histogram?"
      options:
        - {id: count, label: "rate(http_server_request_duration_seconds_count[5m])"}
        - {id: sum, label: "rate(http_server_request_duration_seconds_sum[5m])"}
        - {id: raw, label: "http_server_request_duration_seconds_count"}
      answer: count
      explanation: "`_count` is a counter of observations, one per request, so its rate is requests per second. `rate(_sum)` is seconds of work per second, which is useful too: divide it by rate(_count) to get the average duration."
      hint: Which of these counts requests rather than seconds?
hints:
  - 'Open **Grafana Explore** and type a metric name in the Metrics browser: it lists every label and value that actually exists.'
  - 'Read the suffix: `_total` marks a monotonic counter, `_bucket`/`_count`/`_sum` mark a histogram, and no suffix usually means a gauge or UpDownCounter.'
  - 'To count distinct bucket boundaries, aggregate a `_bucket` metric with `count by (le) (...)` in Explore.'
---

Prometheus and VictoriaMetrics don't enforce metric types at query time. Every series is just a name, a set of labels, and floating-point samples. If you wrap a gauge in `rate()`, the database won't stop you — it will quietly treat every downward dip as a counter reset and draw a completely bogus graph.

Your safeguard is reading the **naming convention** and matching it to the right function:

| Instrument | Behavior | Name pattern | Query it with |
| --- | --- | --- | --- |
| **Counter** (monotonic sum) | Only goes up (resets on restart) | `…_total` (e.g. `shop_checkouts_total`) | `rate()`, `increase()` |
| **Gauge** | Snapshot of current state (up or down) | No type suffix (e.g. `inventory_stock`) | Raw value, `sum()`, `avg_over_time()`, `max_over_time()` |
| **UpDownCounter** | Additive value that can go up or down (e.g. in-flight requests, reserved items) | No `_total` suffix (e.g. `db_client_connection_count`) | Same as a gauge — **never** `rate()` |
| **Histogram** | Distribution of observed values | `…_bucket`, `…_count`, `…_sum` | `histogram_quantile()` on `rate(…_bucket)`; `rate(…_count)` for throughput |

## How a histogram fans out

OpenTelemetry records a single histogram instrument, like `http.server.request.duration`, but VictoriaMetrics stores it as **three related counter families**:

```text
OTLP Histogram: http.server.request.duration (unit: s)
  ├── http_server_request_duration_seconds_bucket{le="0.05", ...}  (cumulative counter <= 50 ms)
  ├── http_server_request_duration_seconds_bucket{le="0.1",  ...}  (cumulative counter <= 100 ms)
  ├── ...
  ├── http_server_request_duration_seconds_bucket{le="+Inf", ...}  (cumulative counter: all requests)
  ├── http_server_request_duration_seconds_count{...}              (total observations)
  └── http_server_request_duration_seconds_sum{...}                (sum of all observed durations)
```

Every part of a histogram is a monotonic counter, which is why you wrap `_bucket`, `_count`, and `_sum` in `rate()` or `increase()`. Notice what is *not* stored: percentiles like p95. You can't mathematically average or sum pre-computed percentiles across instances, so histograms store raw bucket counts and estimate percentiles at query time.

### Common traps

- **Calling `rate()` on an `UpDownCounter`.** Because the name has "Counter" in OpenTelemetry, it's tempting to reach for `rate()`. Because it can decrease, VictoriaMetrics omits `_total` and stores it like a gauge.
- **Forgetting `+Inf` when counting buckets.** Every Prometheus histogram adds an `le="+Inf"` catch-all bucket on top of its explicit upper bounds so observations above the highest boundary are still counted.

> [!NOTE]
> OpenTelemetry attaches instrument metadata when exporting over OTLP. VictoriaMetrics uses that metadata once — at ingestion time — to decide whether to append `_total`. After that, the metric name is all you have at query time.

## Try it

Use **Grafana Explore** or **VMUI** (links below) to inspect the live metrics and answer the five questions below.

### What to look for

Don't guess metric names or bucket counts from memory: type the metric prefix into Explore's autocomplete or run `count by (le) (...)` to verify the exact labels present in the lab.
