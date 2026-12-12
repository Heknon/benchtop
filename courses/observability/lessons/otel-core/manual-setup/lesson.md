---
title: Setting up the SDK yourself
summary: Build the tracer provider, exporter and processor by hand, so you know what opentelemetry-instrument does for you.
kind: code
minutes: 8
concepts: [TracerProvider, BatchSpanProcessor, OTLPSpanExporter, Resource]
assumes: [Creating a span]
sources:
  - "target/opentelemetry-python/exporter/opentelemetry-exporter-otlp-proto-http/src/opentelemetry/exporter/otlp/proto/http/trace_exporter/__init__.py#OTLPSpanExporter"
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/resources/__init__.py#Resource"
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/trace/__init__.py#TracerProvider"
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/trace/export/__init__.py#BatchSpanProcessor"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#set_tracer_provider"
runtime:
  service: billing-job
  auto_instrument: false
checks:
  - id: exported
    type: span
    title: "`run-billing` reaches the Collector"
    where: {name: run-billing}
  - id: resource
    type: span
    title: The service is identified as `billing-job` version `2.3.0`
    where: {name: run-billing, service: billing-job, resource: {service.version: "2.3.0"}}
  - id: children
    type: span
    title: All 3 invoices are exported, none lost at exit
    where: {name: send-invoice, parent: run-billing}
    count: 3
hints:
  - "Wire the SDK *before* `trace.get_tracer(\"billing\")`: create a `Resource`, build a `TracerProvider`, add a `BatchSpanProcessor(OTLPSpanExporter())`, and register it globally."
  - "Use `Resource.create({\"service.name\": \"billing-job\", \"service.version\": \"2.3.0\"})`, pass it to `TracerProvider(resource=resource)`, and call `trace.set_tracer_provider(provider)`."
  - "Call `provider.shutdown()` before the script exits so `BatchSpanProcessor` flushes all buffered spans; `OTLPSpanExporter()` with no arguments automatically reads `OTEL_EXPORTER_OTLP_ENDPOINT`."
---

Every lesson so far ran under `opentelemetry-instrument`, which configured the SDK before your script even started. This lesson runs with plain `python main.py`. Without an SDK registered, the OpenTelemetry **API** is a silent **no-op**: your code runs with zero errors, creates spans, and throws every single one away.

Understanding the manual pipeline matters whenever you write batch jobs, CLIs, serverless functions, or custom services where you don't use the auto-instrumentation wrapper:

```text
Your code (API: trace.get_tracer)
       │  looks up global provider
       ▼
TracerProvider  ◄── Resource (service.name, service.version, ...)
       │  when a span ends
       ▼
BatchSpanProcessor  (buffers spans in memory; flushes on timer or shutdown())
       │  exports batch
       ▼
OTLPSpanExporter  ──► OTLP/HTTP ──► Collector (via OTEL_EXPORTER_OTLP_ENDPOINT)
```

Setting up tracing manually takes four lines, plus a clean shutdown at exit:

```python
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

resource = Resource.create({"service.name": "report-worker", "service.version": "1.4.0"})
provider = TracerProvider(resource=resource)                        # 1. SDK provider
provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter())) # 2. processor → 3. exporter
trace.set_tracer_provider(provider)                                 # 4. register globally

tracer = trace.get_tracer("reports")
with tracer.start_as_current_span("generate-report"):
    ...

provider.shutdown()  # flush buffered spans before process exit
```

- **Resource** identifies *who* is emitting telemetry (`service.name`, `service.version`, environment). `Resource.create()` also merges `OTEL_RESOURCE_ATTRIBUTES` from the environment.
- **BatchSpanProcessor** queues finished spans and exports them in batches on a background thread so tracing doesn't block your application.
- **OTLPSpanExporter** speaks OTLP/HTTP. With no arguments, it reads `OTEL_EXPORTER_OTLP_ENDPOINT` and related `OTEL_EXPORTER_OTLP_*` variables automatically.

> [!WARNING]
> Because `BatchSpanProcessor` buffers spans in memory, short-lived scripts and cron jobs can exit before the background thread flushes. Always call `provider.shutdown()` before exiting so no spans are lost.

### Common traps

- **Calling `trace.get_tracer(...)` before setting the provider.** Register your `TracerProvider` with `trace.set_tracer_provider(provider)` at startup before creating tracers and spans.
- **Using `SimpleSpanProcessor` in production.** `SimpleSpanProcessor` exports every span synchronously on the calling thread — handy for debugging, slow under real traffic. Stick to `BatchSpanProcessor`.
- **Hardcoding the Collector URL.** Passing `endpoint="http://localhost:4318/..."` works locally and breaks in staging/production. Leave `OTLPSpanExporter()` with no arguments so it honors `OTEL_EXPORTER_OTLP_ENDPOINT`.

## Try it

Run the starter **as-is** first: it prints `billing run complete`, yet the **Traces** tab is completely empty.

1. Create a `Resource` with `service.name="billing-job"` and `service.version="2.3.0"`.
2. Create a `TracerProvider` with that resource, attach a `BatchSpanProcessor(OTLPSpanExporter())`, and register it via `trace.set_tracer_provider(provider)`.
3. Call `provider.shutdown()` at the end of the script so all spans flush before exit.

### What to look for

Open the **Traces** tab after running. You should see `run-billing` with all 3 `send-invoice` child spans underneath it, identified as service `billing-job` with resource attribute `service.version: 2.3.0`.
