---
title: Build a dashboard
summary: Build a Grafana dashboard with a service variable, a request-rate panel and a p95 latency panel.
kind: task
minutes: 12
concepts: [Grafana dashboard, panel, template variable, $__rate_interval]
assumes: [rate() on counters, sum by, histogram_quantile]
sources:
  - "scenarios/shop/app.py:238"
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools: ["victoriametrics:grafana", "victoriametrics:dashboards"]
checks:
  - id: dashboard
    type: backend
    backend: victoriametrics
    verify: grafana_dashboard
    title: A saved dashboard whose title contains “My shop”, with at least 2 panels
    title_contains: My shop
    min_panels: 2
  - id: latency
    type: backend
    backend: victoriametrics
    verify: grafana_dashboard
    title: A latency panel using `histogram_quantile` over `rate(`
    title_contains: My shop
    panel_expr_contains: ["histogram_quantile", "rate("]
  - id: variable
    type: backend
    backend: victoriametrics
    verify: grafana_dashboard
    title: A `service` variable that the panels use as `$service`
    title_contains: My shop
    variables: [service]
    panel_expr_contains: ["$service"]
hints:
  - 'Create the variable under **Dashboard settings → Variables**: choose type *Query* and enter `label_values(http_server_request_duration_seconds_count, service_name)`.'
  - 'Filter panels with `service_name=~"$service"`. Using regex `=~` instead of exact `=` keeps the query working when *Multi-value* or *Include All* is enabled.'
  - 'The checker inspects the saved dashboard in Grafana — nothing passes until you click **Save dashboard** (with **My shop** in the title).'
  - 'Want a working reference? Open the provisioned **Signal Shop · overview** dashboard and choose **Edit** on any panel to inspect its query and settings.'
---

Explore is for questions you ask once; a **dashboard** is for health signals you check every day and during every incident. Hardcoding `service_name="checkout"` into every panel doesn't scale — you'd end up maintaining four copies of the same layout.

Instead, production Grafana dashboards rely on two building blocks: **template variables** (a dropdown that rewrites every panel's label filter on the fly) and **`$__rate_interval`** (a dynamic `rate()` window that scales cleanly as you zoom in or out).

```text
Dropdown: service = [checkout, inventory]
   │
   ▼  Grafana expands $service  ──▶  (checkout|inventory)
Panel query:
   ...{service_name=~"$service"}[$__rate_interval]
                   ▲              ▲
                   │              └── auto-sized window for current zoom
                   └── regex =~ required for Multi-value / All
```

## 1. Create the dashboard

In Grafana, go to **Dashboards → New → New dashboard**, open **Settings** (the gear icon), name it **My shop**, and save.

## 2. Add a `service` variable

Under **Settings → Variables → Add variable**, configure a Query variable so Grafana pulls live service names straight from VictoriaMetrics:

| Field | Value |
| --- | --- |
| Type | Query |
| Name | `service` |
| Data source | VictoriaMetrics |
| Query | `label_values(http_server_request_duration_seconds_count, service_name)` |
| Multi-value, Include All option | on |

A **service** dropdown now appears at the top of the dashboard.

## 3. Request rate panel

Click **Add → Visualization**, switch the query editor to **Code**, and enter:

```promql
sum by (service_name) (rate(http_server_request_duration_seconds_count{service_name=~"$service"}[$__rate_interval]))
```

Under **Options**, set the legend to `{{service_name}}` (otherwise Grafana prints the full `{service_name="..."}` label set) and set **Standard options → Unit** to *requests/sec*.

## 4. p95 latency panel

Add a second visualization panel:

```promql
histogram_quantile(0.95, sum by (le, service_name) (rate(http_server_request_duration_seconds_bucket{service_name=~"$service"}[$__rate_interval])))
```

Set the legend to `{{service_name}}` and the unit to *seconds (s)*. Click **Save dashboard**, then press **Check** here.

### Common traps

- **Using `=` instead of `=~` with `$service`.** When *Multi-value* or *Include All* is enabled, Grafana expands `$service` into a regex like `(checkout|inventory)`. Exact `=` matches nothing and blanks out your panels.
- **Forgetting to save.** Unsaved panels live only in your browser tab; the check reads the saved dashboard from Grafana.

> [!NOTE]
> `$__rate_interval` is a built-in Grafana variable that automatically guarantees a window wide enough for `rate()` at any zoom level. Prefer it over a fixed `[5m]` inside dashboard panels.

> [!TIP]
> Want to go further? Add the 5xx error ratio from the earlier lesson as a third panel, or a **Stat** panel for checkouts per minute: `sum(rate(shop_checkouts_total{outcome="ok"}[$__rate_interval])) * 60`.

## What to look for

Toggle the **service** dropdown at the top between **All** and a single service like `checkout`. Both panels should filter in sync, show clean service names in their legends, and label their Y-axes in `req/s` and `s`.
