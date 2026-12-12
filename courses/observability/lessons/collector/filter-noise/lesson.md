---
title: Dropping noise with the filter processor
summary: Stop health checks from reaching any backend, without touching the service.
kind: collector
filename: collector.yaml
minutes: 7
concepts: [filter processor, OTTL conditions]
assumes: [Collector pipelines]
sources:
  - "deploy/collector/base.yaml"
  - "target/opentelemetry-collector-contrib/processor/filterprocessor/config.go#Config"
runtime: {service: web-api}
collector: {settle_s: 2}
checks:
- id: dropped
  type: span
  title: No `GET /healthz` spans get through
  where: {name: GET /healthz}
  count: {max: 0}
- id: kept
  type: span
  title: The 25 real requests still arrive
  where: {name: ~^(GET /api/items|POST /api/orders)$}
  count: {min: 25}
hints:
- 'Define a `filter` processor (for example `filter/healthz`) under `processors:` and add it to `service.pipelines.traces.processors` before `batch`.'
- 'Inside the filter processor, set `error_mode: ignore` and add a `traces:` -> `span:` list of OTTL condition strings.'
- 'Match health checks with an OTTL equality check on `attributes["http.route"]` against `"/healthz"`, wrapped in single quotes so YAML preserves the inner double quotes.'
---

Load balancers and Kubernetes liveness probes hit `/healthz` every few seconds. Each probe generates a real server span, and in quiet periods those probes can easily make up 60–80% of your trace volume. They burn backend ingest budget and drown out actual user requests in trace search.

You *could* patch instrumentation in 40 services to ignore health checks—or you can drop them once, centrally, in the Collector.

## How the `filter` processor works

The `filter` processor evaluates **OTTL** (OpenTelemetry Transformation Language) boolean conditions against each span. Any span matching **at least one** condition in the list is dropped immediately before it reaches downstream processors or exporters:

```text
otlp ──▶ [ filter ] ──(drops matches)──▶ [ batch ] ──▶ otlphttp/lab
```

Notice the order: `filter` goes **before** `batch`. There is no reason to buffer and pack spans you are about to throw away.

Here is a parallel example that drops Prometheus `/metrics` scrape spans and CORS `OPTIONS` preflight requests:

```yaml
processors:
  filter/noise:
    error_mode: ignore
    traces:
      span:
        - 'attributes["http.route"] == "/metrics"'
        - 'attributes["http.request.method"] == "OPTIONS"'
```

Conditions in `traces.span` are **OR-ed**: if any single expression evaluates to true, the span is dropped.

| OTTL expression | Drops spans where… |
|---|---|
| `'attributes["http.route"] == "/metrics"'` | `http.route` equals `/metrics` |
| `'name == "GET /ready"'` | the span name is `GET /ready` |
| `'IsMatch(name, "^OPTIONS ")'` | the span name matches a regex |
| `'attributes["http.response.status_code"] == 200 and attributes["http.route"] == "/ping"'` | both conditions are true |

Setting `error_mode: ignore` is standard practice: if a span doesn't have `http.route` at all, the processor skips the error and keeps the span instead of failing the batch.

## Common traps

> [!WARNING]
> **Defined ≠ enabled.** Adding `filter/healthz:` under `processors:` does nothing until you also add `filter/healthz` to `service.pipelines.traces.processors`. The Collector will start with zero errors and quietly forward every span.

> [!TIP]
> **YAML quoting:** OTTL string literals use double quotes (`"/healthz"`). Wrap the whole OTTL condition in single quotes (`'...'`) in YAML so you don't have to escape every inner quote. If your config has a syntax error, the Console shows the Collector's own validation error before traffic runs.

## Try it

`traffic.py` sends 55 spans from `web-api`: 20 `GET /api/items`, 5 `POST /api/orders`, and 30 `GET /healthz` probes (all carrying `http.route`). The starter config forwards everything.

Add a `filter` processor that drops the `/healthz` spans and wire it into the `traces` pipeline ahead of `batch`.

**What to look for:** the Console confirms 55 requests were sent, while the **Traces** tab shows only the 25 real API requests (`GET /api/items` and `POST /api/orders`) and zero `GET /healthz` spans.

