---
title: Metrics from spans
summary: Use the spanmetrics connector to turn traces into request-rate, error and duration metrics.
kind: collector
filename: collector.yaml
minutes: 9
concepts: [connectors, spanmetrics, RED metrics]
assumes: [Collector pipelines, Histograms]
sources:
  - "deploy/collector/base.yaml"
  - "target/opentelemetry-collector-contrib/connector/spanmetricsconnector/config.go#Config"
runtime:
  service: catalog
collector:
  settle_s: 3
checks:
  - id: calls
    type: metric
    title: "A `traces.span.metrics.calls` counter, split by `span.name`"
    name: traces.span.metrics.calls
    instrument: counter
    attributes: [span.name, status.code]
  - id: duration
    type: metric
    title: "A `traces.span.metrics.duration` histogram"
    name: traces.span.metrics.duration
    instrument: histogram
  - id: traces-too
    type: span
    title: The spans themselves still reach the inspector
    where: {name: "~^GET "}
    count: {min: 10}
hints:
  - "Define `spanmetrics:` under a top-level `connectors:` block (not `processors:`) and set `metrics_flush_interval: 1s` so it flushes before this short run ends."
  - "A connector bridges two pipelines: keep `otlphttp/lab` AND add `spanmetrics` in `service.pipelines.traces.exporters` so spans fan out to both."
  - "Add a new metrics pipeline (e.g. `metrics/red:`) with `receivers: [spanmetrics]`, `processors: [batch]`, and `exporters: [otlphttp/lab]`."
---

Traces are built for debugging individual slow or failed requests, not for evaluating 30-day SLO burn rates—scanning billions of raw spans for every dashboard refresh is far too slow and expensive. Yet every server span already contains all three **RED** signals: a request (**R**ate), its status (**E**rrors), and how long it took (**D**uration).

Instead of hand-instrumenting duplicate counters and histograms in every service, you can let the Collector's **`spanmetrics` connector** derive RED metrics directly from spans in flight.

## How a connector bridges two pipelines

A **connector** is a hybrid component: it acts as an **exporter** at the end of one pipeline and as a **receiver** at the start of another. That lets telemetry cross signal boundaries (`traces` → `metrics`):

```text
otlp ──▶ [ batch ] ──┬──▶ otlphttp/lab          (traces pipeline: raw spans)
                     └──▶ spanmetrics            (connector as exporter)
                               │
                               ▼                 (connector as receiver)
                          [ batch ] ──▶ otlphttp/lab   (metrics pipeline: RED metrics)
```

Notice the fan-out in `traces.exporters`: listing both `otlphttp/lab` and `spanmetrics` sends every span to your trace backend *and* feeds the connector at the same time.

Here is a parallel example configuring `spanmetrics` with custom buckets and an extra dimension (`http.route`), feeding a `metrics/from-spans` pipeline:

```yaml
connectors:
  spanmetrics:
    metrics_flush_interval: 5s
    histogram:
      explicit:
        buckets: [5ms, 25ms, 100ms, 500ms, 2s]
    dimensions:
      - name: http.route

service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [batch]
      exporters: [otlp/jaeger, spanmetrics]
    metrics/from-spans:
      receivers: [spanmetrics]
      processors: [batch]
      exporters: [prometheusremotewrite]
```

Out of the box, `spanmetrics` emits two metrics—a `traces.span.metrics.calls` counter and a `traces.span.metrics.duration` histogram—labeled by `service.name`, `span.name`, `span.kind`, and `status.code`, plus any `dimensions` you opt into.

## Common traps

> [!WARNING]
> **Forgetting the flush interval:** `metrics_flush_interval` defaults to **60s**. In a short-lived lab run (a few seconds), the default emits nothing before the Collector shuts down. Set `metrics_flush_interval: 1s` here so metrics flush in time.

> [!TIP]
> **Always derive metrics *before* tail sampling.** If you wire `spanmetrics` after a `tail_sampling` processor that drops 90% of traces, your derived request rate will be 90% too low and your error rate will be wildly inflated.

Also avoid *replacing* `otlphttp/lab` with `spanmetrics` in `traces.exporters`—keep both in the list so your spans still reach the inspector.

## Try it

`traffic.py` sends 40 `GET` spans from the `catalog` service (`/products`, `/products/{id}`, `/search`) with occasional errors and realistic durations—and zero metric instrumentation.

Add a `spanmetrics` connector (`metrics_flush_interval: 1s`, explicit histogram buckets), fan out to it from the `traces` pipeline, and create a `metrics` pipeline that receives from `spanmetrics` and exports to `otlphttp/lab`.

**What to look for:** open the **Metrics** tab to see `traces.span.metrics.calls` (split by `span.name` and `status.code`) and `traces.span.metrics.duration`—metrics the Collector synthesized on its own. Check the **Traces** tab as well to confirm all 40 `GET` spans still arrived.

