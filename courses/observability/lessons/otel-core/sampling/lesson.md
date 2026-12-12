---
title: Sampling
summary: Keep a representative fraction of traces, and keep whole traces, not fragments.
kind: code
minutes: 8
concepts: [head sampling, TraceIdRatioBased, ParentBased, tail sampling]
assumes: [Setting up the SDK yourself]
sources:
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/resources/__init__.py#Resource"
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/trace/__init__.py#TracerProvider"
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/trace/sampling.py#ParentBased"
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/trace/sampling.py#TraceIdRatioBased"
  - "target/opentelemetry-python/exporter/opentelemetry-exporter-otlp-proto-http/src/opentelemetry/exporter/otlp/proto/http/trace_exporter/__init__.py#OTLPSpanExporter"
runtime:
  service: search-api
  auto_instrument: false
checks:
  - id: sampled
    type: span
    title: Roughly 1 in 5 of the 200 requests are kept (15 to 70 traces)
    where: {name: handle-search, parent: root}
    count: {min: 15, max: 70}
  - id: whole
    type: span
    title: Kept traces are whole; children follow their parent's decision
    where: {name: query-index, parent: handle-search}
    count: {min: 15, max: 70}
hints:
  - "`TracerProvider` takes a `sampler=` keyword argument. Wrap a ratio sampler in `ParentBased(...)` so child spans always match their root."
  - "Use `TraceIdRatioBased(0.2)` as the root sampler inside `ParentBased(...)` to keep ~20% of traces."
  - "Pass `sampler=ParentBased(TraceIdRatioBased(0.2))` to `TracerProvider(resource=..., sampler=...)`."
---

At 10,000 requests per second, exporting every trace saturates your network and balloons storage costs — and 99% of those traces are identical healthy `200 OK` responses. A **sampler** keeps a representative fraction of traces while discarding the rest, with one critical requirement: **keep whole traces, never broken fragments**.

The standard production sampler combines two pieces: `ParentBased` and `TraceIdRatioBased`:

```text
New span starts
      │
      ├── Has a parent? (local or remote via traceparent)
      │     ├── Parent sampled (…-01)     ──► KEEP
      │     └── Parent NOT sampled (…-00) ──► DROP
      │
      └── Root span (no parent)
            └── TraceIdRatioBased(0.1)    ──► deterministic check on trace_id
                  ├── within 10%          ──► KEEP  (propagates …-01 flag)
                  └── outside 10%         ──► DROP  (propagates …-00 flag)
```

In code, you pass the sampler when constructing `TracerProvider`:

```python
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

provider = TracerProvider(
    resource=Resource.create({"service.name": "catalog-api"}),
    sampler=ParentBased(TraceIdRatioBased(0.1)),  # keep 10% of root traces, whole
)
```

- **`TraceIdRatioBased(0.1)`** hashes the `trace_id` deterministically to keep ~10% of traces.
- **`ParentBased(...)`** checks whether an incoming parent already made a decision (carried in the `traceparent` flags: `…-01` for sampled, `…-00` for dropped) and obeys it. It only invokes the ratio rule on **root spans**.

This is **head sampling**: the decision happens up front when the root span starts, before anyone knows whether the request will error or stall. It's cheap and needs zero buffering, but it can drop an occasional rare error. When you must keep *100%* of errors and slow traces, pair it with **tail sampling** in the Collector (`tail_sampling` processor), which buffers complete traces briefly before deciding.

> [!NOTE]
> Under `opentelemetry-instrument`, you configure this exact sampler with environment variables — no code changes needed: `OTEL_TRACES_SAMPLER=parentbased_traceidratio` and `OTEL_TRACES_SAMPLER_ARG=0.2`.

### Common traps

- **Using `TraceIdRatioBased` without `ParentBased`.** If an upstream checkout service samples at 100% and a downstream service runs bare `TraceIdRatioBased(0.2)`, the downstream service drops 80% of its spans even though the parent kept the trace — leaving holes in your waterfalls. Always wrap ratio samplers in `ParentBased(...)`.
- **Expecting head sampling to retain every failure.** Because the decision is made at span start, an exception thrown 50 ms later cannot un-drop a span. Use Collector tail sampling for error-based retention.

## Try it

Run the starter **as-is** first — all 200 search requests are exported to **Traces**. Then update `TracerProvider(...)` to attach a `ParentBased(TraceIdRatioBased(0.2))` sampler so roughly 1 in 5 traces are kept.

### What to look for

Open the **Traces** tab after running. You should see roughly 35–45 traces (within 15–70) instead of 200, and **every** exported `handle-search` trace should contain its `query-index` child span — zero orphaned fragments.
