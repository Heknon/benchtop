---
title: Exemplars
summary: Link a point on a latency histogram to a real trace, so a spike leads straight to an example request.
kind: code
minutes: 7
concepts: [exemplars, metric-to-trace correlation]
assumes: [Histograms, Creating a span]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#start_as_current_span"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/instrument.py#record"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#get_tracer"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/__init__.py#get_meter"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/__init__.py#create_histogram"
runtime: {service: search-api}
checks:
- id: hist
  type: metric
  title: '`search.duration` is a histogram in seconds'
  name: search.duration
  instrument: histogram
  unit: s
  max: {lte: 5}
  max_hint: 'With unit `s`, record seconds: `time.perf_counter()` differences already are.'
- {id: exemplars, type: metric, title: Its data points carry exemplars that point at traces, name: search.duration, exemplars: true}
- id: spans
  type: span
  title: Each search is a `search` span
  where: {name: search}
  count: {min: 20}
hints:
  - "The SDK can only attach a `trace_id` and `span_id` to a metric measurement if a span is *currently active* when `.record()` runs."
  - "Check where `duration.record(...)` sits relative to the `with tracer.start_as_current_span(\"search\")` block."
  - "Indent `duration.record(time.perf_counter() - start)` one level so it executes inside the `with` block before the span closes."
---

Your alert fires: p99 latency jumped to 800 ms at 14:02. The histogram confirms the spike happened, but it can't tell you *why*. Traces have the answer, yet hunting through millions of traces around 14:02 to find one slow request is tedious guesswork.

An **exemplar** bridges metrics and traces. It attaches a representative sample — the exact measurement plus the active `trace_id` and `span_id` — directly to a metric data point:

```text
Metrics (aggregated)                        Traces (individual request)
payment.charge.duration                     trace_id: 9f3c...a120
  bucket ≤ 0.05s : 41                       └─ charge-payment (184 ms)
  bucket ≤ 0.25s :  3 ── exemplar ────────►    span_id: 7b2e...
                         val=0.184s            app.gateway: "stripe"
                         trace_id=9f3c...      db.query: 162 ms  ◄── root cause
```

With the default exemplar filter (`OTEL_METRICS_EXEMPLAR_FILTER=trace_based`), the Python SDK attaches exemplars **automatically** — no extra arguments needed — as long as `.record()` runs **while a sampled span is active**:

```python
start = time.perf_counter()
with tracer.start_as_current_span("charge-payment"):
    call_gateway()
    charge_duration.record(time.perf_counter() - start)  # inside span → gets trace_id + span_id

# Recording out here has no active span → just a bare number, no exemplar
```

> [!NOTE]
> Backend support varies. Prometheus and Grafana render exemplars as clickable dots overlaid on latency charts; VictoriaMetrics accepts OTLP exemplars but does not store them. Signal Lab's inspector shows the raw exemplars exported by the SDK.

### Common traps

- **Recording after the `with` block exits.** It's natural to measure `time.perf_counter() - start` right after a `with` block finishes, but exiting the block pops the span from context. Move `.record()` to the last line *inside* the block (or a `finally` inside it).
- **Expecting exemplars for unsampled traces.** Under `trace_based` filtering, measurements recorded inside an unsampled span do not attach exemplars — otherwise the link would point to a trace that was never exported.
- **Mismatched units.** `time.perf_counter()` returns seconds, which already matches `unit="s"`. Don't multiply by 1000.

## Try it

1. Run the starter **as-is** and check the **Metrics** tab — `search.duration` records all 25 searches, but has no exemplar links because `.record()` runs after each span ends.
2. Move `duration.record(...)` inside the `with tracer.start_as_current_span("search")` block and run again.

### What to look for

In the **Metrics** tab, the `search.duration` card now displays an **exemplar → trace** link. Click it to jump straight to the slow `search` span in the **Traces** waterfall.
