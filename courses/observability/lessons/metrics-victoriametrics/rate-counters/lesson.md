---
title: rate() and increase()
summary: Turn ever-growing counters into per-second rates and totals over a window.
kind: query
minutes: 6
concepts: [counter, rate, increase, range vector, counter reset]
assumes: [Selecting series with label matchers]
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
    - {label: Raw counter (don't graph this), query: "shop_checkouts_total"}
    - {label: Checkouts per second, query: "rate(shop_checkouts_total[5m])"}
    - {label: Checkouts in the last hour, query: "increase(shop_checkouts_total[1h])"}
checks:
  - id: uses-rate
    type: query
    title: Use `rate()` over a `[5m]` window
    must_include: ["rate(", "[5m]"]
    expect: {rows: {min: 1}}
    success: That's a per-second rate averaged over 5 minutes.
  - id: answer
    type: query
    title: Failed checkouts per second, per series
    reference: 'rate(shop_checkouts_total{outcome="failed"}[5m])'
    tolerance: 0.05
    hint: Filter on `outcome="failed"` inside the selector, then wrap it in `rate(...[5m])`.
    success: A small, steady number. That's what a healthy error rate looks like.
hints:
  - '`rate()` takes a *range vector*: a selector followed immediately by a time window in square brackets, like `metric{...}[5m]`.'
  - 'Keep the selector from the starter (`shop_checkouts_total{outcome="failed"}`), attach `[5m]` right after the closing brace, and wrap the whole expression in `rate(...)`.'
  - 'Make sure `[5m]` is inside the parentheses of `rate(...)`, right next to `}` — not outside.'
---

Graph a raw counter like `http_server_request_duration_seconds_count` and you get a rising staircase that slams back to zero every time a process restarts. "4,812 requests since Tuesday's deploy" tells you almost nothing about whether traffic spiked five minutes ago or stalled completely.

With counters, the raw value is rarely the question. You want to know **how fast it is growing**:

```text
Raw counter (cumulative since boot):
  400 |       /
  200 |     /   |   /   <-- process restart resets counter to 0
    0 |___/_____|__/___

rate(counter[5m]) (per-second slope):
  2.0 | _______________  <-- restart handled automatically; steady rate
  0.0 |________________
```

## Turning a counter into a rate

Attach a lookback window (`[5m]`) to turn an instant selector into a **range vector**, then pass it to `rate()` or `increase()`:

```promql
# Per-second request rate for storefront, averaged over 5 minutes
rate(http_server_request_duration_seconds_count{service_name="storefront"}[5m])

# Total requests handled by storefront in the last hour
increase(http_server_request_duration_seconds_count{service_name="storefront"}[1h])
```

Under the hood, `increase(x[1h])` is just `rate(x[1h]) * 3600`. Pick the one that fits your audience:

| Function | Output unit | Best for |
| --- | --- | --- |
| `rate(x[5m])` | events / second | Time-series graphs, alerts, and comparing windows (the unit stays "per second" whether you use `[1m]` or `[15m]`) |
| `increase(x[1h])` | total events in window | Human-readable totals ("37 failed checkouts in the last hour") |

Both functions automatically detect **counter resets**. If a counter drops from `400` to `12` between samples, `rate()` recognizes that the process restarted and adds `12` to the growth instead of reporting `-388`.

## Choosing the window

The `[5m]` window controls how far back each point looks to compute its slope:

- **Too short** (shorter than 2x your scrape/export interval): there aren't enough samples in the window, so graphs show gaps or drop to zero. The shop exports every 5 seconds, so `[1m]` is reactive (and noisy), while `[5m]` is a calm default.
- **Too long** (`[30m]`): smooths out jitter, but delays alerts and hides short spikes.

### Common traps

- **Never call `rate()` on a gauge.** Gauges (like `inventory_stock`) naturally go down. When a gauge drops from `50` to `45`, `rate()` mistakes the drop for a counter reset and invents a fake spike of `+45`.
- **Putting `[5m]` in the wrong place.** The duration attaches to the *selector* inside `rate(...)`, like `rate(metric{a="b"}[5m])` — not `rate(metric{a="b"})[5m]`.

> [!TIP]
> MetricsQL lets you omit the window — `rate(metric)` automatically picks a lookback matching the query step. It's convenient in Grafana, but write `[5m]` explicitly while learning (and whenever your query must also run on standard Prometheus).

## Try it

Return the per-second rate of **failed** checkouts (`shop_checkouts_total`) over the last 5 minutes. Keep every series (no `sum` yet).

### What to look for

Instead of an ever-climbing integer, you should see a small, steady decimal (well below `1` checkout/sec) representing the shop's baseline failure rate.
