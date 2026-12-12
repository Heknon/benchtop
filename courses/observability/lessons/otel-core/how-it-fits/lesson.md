---
title: How OpenTelemetry fits together
summary: The five moving parts, and the path a span takes from your code to a backend.
kind: quiz
minutes: 4
concepts: [API, SDK, OTLP, Collector, backend]
assumes: []
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#get_tracer"
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/trace/__init__.py#TracerProvider"
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/environment_variables/__init__.py#OTEL_EXPORTER_OTLP_ENDPOINT"
  - "target/opentelemetry-python-contrib/opentelemetry-instrumentation/src/opentelemetry/instrumentation/auto_instrumentation/__init__.py#run"
  - "target/opentelemetry-collector/receiver/otlpreceiver/config.go#Config"
  - "deploy/collector/base.yaml"
quiz:
  questions:
    - id: api-sdk
      prompt: A library author wants their package to emit spans without forcing users into any vendor. What should the library depend on?
      options:
        - {id: api, label: "The OpenTelemetry API (`opentelemetry-api`) only"}
        - {id: sdk, label: "The OpenTelemetry SDK with an OTLP exporter"}
        - {id: vendor, label: "A vendor agent"}
      answer: api
      explanation: The API is a thin, no-op-by-default interface. Applications install the SDK and decide where data goes; libraries never should.
      hint: Think about who should decide where the data ends up, the library or the application.
    - id: otlp
      prompt: What is OTLP?
      options:
        - {id: protocol, label: "The wire protocol and data model OpenTelemetry uses to send telemetry"}
        - {id: backend, label: "An open-source storage backend"}
        - {id: lang, label: "A query language for traces"}
      answer: protocol
      explanation: OTLP (gRPC or HTTP, protobuf or JSON) is how SDKs, Collectors and backends exchange traces, metrics and logs.
      hint: Look at what the letters stand for — OpenTelemetry Protocol.
    - id: collector
      prompt: In this lab, why does telemetry go through a Collector instead of straight to the backends? Pick all that apply.
      multiple: true
      options:
        - {id: fanout, label: "One stream can be fanned out to several backends"}
        - {id: process, label: "Data can be batched, filtered, redacted or sampled in one place"}
        - {id: decouple, label: "Apps only need to know one endpoint; backends can change without redeploying them"}
        - {id: required, label: "The SDK can't export without a Collector"}
      answer: [fanout, process, decouple]
      explanation: The SDK can export directly to any OTLP-compatible backend, but a Collector decouples apps from backends and centralises processing.
      hint: Ask whether the Collector is strictly mandatory, or an architectural buffer that adds routing and processing.
    - id: env
      prompt: The lab runs your code as `opentelemetry-instrument python main.py`. Where does the SDK learn the export endpoint?
      options:
        - {id: env, label: "From `OTEL_*` environment variables such as `OTEL_EXPORTER_OTLP_ENDPOINT`"}
        - {id: code, label: "From a hard-coded URL in the lesson's starter code"}
        - {id: backend, label: "It discovers the backend automatically"}
      answer: env
      explanation: Auto-configuration reads the standard `OTEL_*` variables. Open the Environment tab in any code lesson to see them.
      hint: The starter code never imports an exporter or mentions a URL, so the config has to come from the process environment.
---

Every time an engineering team switches observability vendors—or adds a second backend for metrics or long-term storage—they used to face the same painful chore: ripping out proprietary agents and rewriting instrumentation across dozens of services.

OpenTelemetry (OTel) eliminates that coupling. It is a vendor-neutral standard for **producing and transporting** three signals: **traces**, **metrics**, and **logs**. Crucially, it does not store or visualize anything—that stays the backend's job.

Five moving parts make the pipeline work:

| Part | Role | Who owns it |
|---|---|---|
| **API** | Thin interfaces your code calls (`get_tracer()`, `start_as_current_span()`, `create_counter()`). Safe no-op if no SDK is installed. | Both libraries and applications |
| **SDK** | The runtime implementation: generates IDs, samples, batches, and exports recorded signals. | Applications only |
| **OTLP** | The wire protocol and data model spoken over gRPC (`:4317`) or HTTP (`:4318`). | Everything in the pipeline |
| **Collector** | An optional proxy/pipeline that receives, transforms (filters, redacts, tail-samples), and fans out telemetry. | Platform / infra team |
| **Backend** | Stores, indexes, and queries the data (Jaeger, Elastic, VictoriaMetrics, Grafana Tempo, Datadog, etc.). | Platform / vendor |

In Signal Lab, every span you emit travels along this path:

```text
your code ──API──▶ SDK ──OTLP──▶ Collector ──┬──▶ Jaeger / Elastic / VictoriaMetrics …
                   ▲                         └──▶ Signal Lab live inspector
                   │
      OTEL_* env vars (endpoint, service.name, protocol)
```

Notice the boundary: your application code only ever imports the **API**, and the **SDK** only speaks **OTLP** to whatever address `OTEL_EXPORTER_OTLP_ENDPOINT` specifies. Swapping backends, adding a second destination, or redacting PII happens in Collector config—without touching or redeploying application code.

### API vs. SDK: why the split matters

If you maintain an HTTP client or database driver, you want to emit spans when users call your library, but you cannot dictate where those users send their telemetry. By depending **only** on `opentelemetry-api`, your library adds near-zero overhead when a caller doesn't use OTel, and lights up automatically the moment the caller installs and configures the SDK.

### Common traps

- **Looking for "the OpenTelemetry UI."** OTel stops at OTLP export. You always pair it with a backend (or Signal Lab's built-in inspector) to view traces and metrics.
- **Hardcoding exporter URLs in application code.** Keep export destinations in `OTEL_*` environment variables so the same container image works locally, in staging, and in production.
- **Thinking the Collector is mandatory.** An SDK *can* export OTLP directly to a backend. Teams add a Collector to decouple deploys from backend changes, centralize batching/redaction, and fan out one stream to multiple tools.

> [!TIP]
> Already comfortable with OTel's architecture? You can mark this module as known on the course page and jump straight to **Your first span**.

## Try it

Answer the four questions below to lock in which component owns which job. Once you move on to the first coding lesson, open the **Environment** tab under the editor to see the exact `OTEL_*` variables wiring the SDK to the lab's Collector.
