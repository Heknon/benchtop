---
title: Selecting series
summary: Find OpenTelemetry metrics under their Prometheus names and narrow them down with label matchers.
kind: query
minutes: 5
concepts: [time series, label matcher, OTLP name mapping]
assumes: [What a metric is]
sources:
  - "scenarios/shop/app.py:339"
  - "scenarios/shop/app.py:238"
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
query:
  backend: victoriametrics
  language: metricsql
  range_s: 900
  examples:
  - {label: Every stock gauge, query: inventory_stock}
  - {label: One product, query: 'inventory_stock{app_product_sku="TEL-001"}'}
  - {label: Regex match, query: 'http_server_request_duration_seconds_count{http_route=~"/api/.*"}'}
checks:
- id: selector
  type: query
  title: Use a label matcher on `http_response_status_code`
  must_include: [http_server_request_duration_seconds_count, http_response_status_code]
  expect:
    rows: {min: 1}
  success: You are filtering on a label.
  must_match:
  - {pattern: 'service_name\s*=~?\s*"payments"', message: Narrow it to the payments service with a `service_name` label filter.}
  - {pattern: status_code\s*=\s*"402"|status_code\s*!=\s*"200"|status_code\s*!~\s*"2, message: 'Select the declined payments:
      the `402` status code.'}
- {id: answer, type: query, title: Return every non-2xx counter series from `payments`, reference: 'http_server_request_duration_seconds_count{service_name="payments",
    http_response_status_code!~"2.."}', hint: Filter on both `service_name` and the status code. `!~"2.."` means "does not
    match the regex 2.."., success: Those are the card declines. Every distinct label combination is its own series.}
hints:
  - 'Label matchers go inside curly braces after the metric name, separated by commas: `metric{label1="a", label2="b"}`.'
  - 'Use `!=` to exclude one exact value, or `!~` to exclude everything matching a regex. Any 2xx status code matches `"2.."` (a `2` followed by any two characters).'
  - 'Keep `service_name="payments"` in the starter selector and add a second matcher on `http_response_status_code` using `!~`.'
---

Query a bare metric name in VictoriaMetrics and you rarely get one line back — you get dozens. That's because every unique combination of a **metric name** and its **labels** is stored as a separate **time series**.

```text
Metric name + unique label set  =  one time series

inventory_stock{app_product_sku="TEL-001", service_name="inventory", ...}  ──▶ [t0: 42, t1: 41, t2: 41]
inventory_stock{app_product_sku="TEL-002", service_name="inventory", ...}  ──▶ [t0: 15, t1: 14, t2: 14]
```

If a service has 4 routes, 3 status codes, and 2 restarts, a single HTTP metric already fans out into 24 series. Selecting only the series you care about is the first step in every MetricsQL query.

## From OpenTelemetry names to Prometheus names

The shop emits metrics over OpenTelemetry (OTLP). When VictoriaMetrics ingests them, it translates names and attributes into Prometheus conventions:

| OpenTelemetry | In VictoriaMetrics |
| --- | --- |
| `http.server.request.duration` (histogram, unit `s`) | `http_server_request_duration_seconds_bucket`, `_count`, `_sum` |
| `shop.checkouts` (counter) | `shop_checkouts_total` |
| `inventory.stock` (gauge) | `inventory_stock` |
| attribute `http.response.status_code` | label `http_response_status_code` |
| resource attribute `service.name` | label `service_name` |

Dots become underscores, units are appended (`s` becomes `_seconds`), and monotonic counters gain `_total`. Resource attributes such as `service.version` and `deployment.environment.name` are attached as labels to every series the process sends.

## Filtering with label matchers

Put matchers inside `{...}` right after the metric name, separated by commas (all matchers must match — logical AND):

| Matcher | Meaning | Example |
| --- | --- | --- |
| `=` | exact match | `inventory_stock{app_product_sku="TEL-001"}` |
| `!=` | not equal | `shop_checkouts_total{outcome!="ok"}` |
| `=~` | matches regex | `http_server_request_duration_seconds_count{service_name="storefront", http_route=~"/api/.*"}` |
| `!~` | does not match regex | `http_server_request_duration_seconds_count{service_name="storefront", http_route!~"/health.*"}` |

### Common traps

- **Regex matchers are fully anchored.** Unlike `grep`, `=~` wraps your pattern in `^...$`. Writing `http_route=~"/api"` will *not* match `/api/products` — you need `http_route=~"/api.*"`.
- **Labels are strings.** Even numeric HTTP status codes are stored as strings, so always quote them: `"402"`, not `402`.
- **Process restarts create new series.** Every restart generates a new `service_instance_id` label, so you may see two series for the exact same route and status code.

> [!NOTE]
> Selecting a raw counter returns its cumulative total since each process started. That's useful for discovering which series exist, but terrible for graphs — the next lesson introduces `rate()` to fix that.

> [!TIP]
> Seeing two series where you expected one? Check `service_instance_id` in the labels: a container restart starts a fresh series alongside the old one.

## Try it

Start from the selector in the editor and narrow `http_server_request_duration_seconds_count` to the `payments` service where `http_response_status_code` is **not** 2xx.

### What to look for

You should see series on the `/charge` route with `http_response_status_code="402"` (the simulated card declines). Notice how the raw counter values only climb over time.
