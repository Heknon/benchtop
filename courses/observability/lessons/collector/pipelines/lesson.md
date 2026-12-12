---
title: Collector pipelines
summary: Read the lab's own Collector config, and learn where batching, filtering and sampling belong.
kind: quiz
minutes: 6
concepts: [receiver, processor, exporter, pipeline, connector]
assumes: [What OTLP is]
sources:
  - "deploy/collector/base.yaml"
  - "target/opentelemetry-collector-contrib/processor/transformprocessor/config.go#Config"
  - "target/opentelemetry-collector-contrib/processor/filterprocessor/config.go#Config"
  - "target/opentelemetry-collector-contrib/processor/attributesprocessor/config.go#Config"
  - "target/opentelemetry-collector-contrib/processor/tailsamplingprocessor/config.go#Config"
  - "target/opentelemetry-collector-contrib/connector/spanmetricsconnector/config.go#Config"
  - "target/opentelemetry-collector-contrib/connector/countconnector/config.go#Config"
quiz:
  questions:
    - id: receiver
      prompt: In this lab, every pipeline starts with the same component. Which one receives your code's telemetry?
      options:
        - {id: otlp, label: "The `otlp` receiver (gRPC :4317, HTTP :4318)"}
        - {id: lab, label: "The `otlphttp/lab` exporter"}
        - {id: batch, label: "The `batch` processor"}
      answer: otlp
      explanation: Receivers are how data gets in. One receiver can feed many pipelines, which is how the lab fans out to every backend.
    - id: order
      prompt: Why does `memory_limiter` come first in each pipeline's processor list?
      options:
        - {id: first, label: "It must see data before anything else buffers it, so it can refuse data when memory runs low"}
        - {id: alpha, label: "Processors run in alphabetical order"}
        - {id: none, label: "Order doesn't matter"}
      answer: first
      explanation: Processors run in the order listed. The memory limiter goes first so it can apply back-pressure; batch usually goes last before export.
    - id: drop
      prompt: You want to stop health-check spans (`GET /healthz`) from reaching any backend, without changing services. Where?
      options:
        - {id: filter, label: "A `filter` processor in the traces pipelines"}
        - {id: exporter, label: "In each backend's exporter config"}
        - {id: receiver, label: "Turn off the OTLP receiver's HTTP protocol"}
      answer: filter
      explanation: The `filter` processor drops spans, metrics or logs matching OTTL conditions, like this lab's `filter/lab-runs` does for metrics.
    - id: tail
      prompt: You want to keep 100% of traces with errors and 5% of the rest. What do you need?
      options:
        - {id: tail, label: "The `tail_sampling` processor in a Collector that sees whole traces"}
        - {id: head, label: "A `TraceIdRatioBased(0.05)` sampler in every SDK"}
        - {id: batch, label: "A bigger `batch` timeout"}
      answer: tail
      explanation: Head samplers decide before the outcome is known. Tail sampling buffers spans per trace and decides once it's complete. With several Collectors, route by trace id so each trace lands on one instance.
    - id: fanout
      prompt: How does adding a new backend plugin to this lab change the Collector config?
      options:
        - {id: merge, label: "It adds a config file with its own exporter and pipelines; the Collector merges all `--config` files"}
        - {id: edit, label: "You edit base.yaml to add the exporter to every pipeline"}
        - {id: restart, label: "Backends pull data from the Collector, so nothing changes"}
      answer: merge
      explanation: Each plugin ships `collector.yaml`. Maps merge across `--config` files, and new pipeline names don't collide, so plugins never edit each other.
---
The **OpenTelemetry Collector** is a vendor-neutral telemetry pipeline that sits between your services and your observability backends. Without it, every service has to know where to send data, how to batch it, what to redact, and how to sample it—and changing any of those means redeploying dozens of apps.

With a Collector in the middle, apps speak plain OTLP to one local endpoint, and you control routing, filtering, redaction, and sampling in one YAML file.

## The four building blocks

Every Collector config declares components at the top level, then wires them together under `service.pipelines`:

| Component | Role | Examples |
|---|---|---|
| **Receivers** | Ingest data into the Collector | `otlp`, `prometheus`, `filelog`, `hostmetrics` |
| **Processors** | Transform, filter, batch, or sample in flight | `memory_limiter`, `filter`, `attributes`, `transform`, `tail_sampling`, `batch` |
| **Exporters** | Send data out to a backend or another Collector | `otlp`, `otlphttp`, `debug`, `prometheusremotewrite` |
| **Connectors** | Bridge two pipelines (exporter of one, receiver of another) | `spanmetrics`, `routing`, `count` |

Pipelines are isolated per **signal** (`traces`, `metrics`, `logs`), and you can run multiple pipelines for the same signal by adding a `/suffix`:

```text
                    ┌─▶ [memory_limiter → batch] ─▶ otlp/jaeger    (traces/jaeger)
otlp (receiver) ────┤
                    └─▶ [memory_limiter → filter → batch] ─▶ otlphttp/lab  (traces/lab)
```

One receiver can feed many pipelines at once—that is how a Collector fans the same telemetry out to multiple backends without duplicating ingestion.

## Processor order matters

Processors execute **strictly in the order listed** in `service.pipelines`:

```yaml
service:
  pipelines:
    traces/jaeger:
      receivers: [otlp]
      processors: [memory_limiter, filter/healthz, batch]
      exporters: [otlp/jaeger]
```

- **`memory_limiter` goes first** so it sees incoming data before anything buffers it and can apply back-pressure before the Collector OOM-kills.
- **Filtering, redaction, and sampling go in the middle** so dropped data is never batched or exported.
- **`batch` goes last** so surviving items are packed into efficient network payloads right before export.

> [!WARNING]
> Declaring a component under `processors:`, `receivers:`, or `exporters:` does nothing on its own. A component is only active if it is referenced in at least one pipeline under `service.pipelines`.

## Composing configs cleanly

The Collector accepts multiple `--config` flags and merges their top-level maps. If you name components with a `/suffix` (like `otlp/jaeger` or `batch/lab`) and give each backend its own named pipeline (`traces/jaeger`), you can add or remove backends by dropping in a config file without editing a shared base file.

> [!TIP]
> The `type/name` syntax (such as `otlphttp/lab` vs `otlphttp/prod`) creates independent instances of the same component type with different settings.

## Try it

Open the **Stack** page in another tab to inspect this lab's live Collector configuration.

**What to look for:** trace the pipeline diagrams from receiver through processors to exporters, then check the raw merged YAML files underneath to see how plugins plug into the Collector. Use what you find to answer the questions below.

