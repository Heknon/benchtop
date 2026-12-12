---
title: Your first span
summary: Create a span, run it, and follow it through the Collector into real backends.
kind: code
minutes: 4
concepts: [span, tracer, auto-configuration]
assumes: []
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#start_as_current_span"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#set_attribute"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#get_tracer"
runtime:
  service: hello-otel
checks:
  - id: span
    type: span
    title: Export a span named `say-hello`
    where: {name: say-hello}
  - id: attr
    type: span
    title: Give it a `greeting.name` attribute
    where: {name: say-hello, attributes: {greeting.name: "*"}}
hints:
  - "Rename the span argument passed to `tracer.start_as_current_span(...)`, then attach an attribute to the yielded `span` object."
  - "Inside the `with tracer.start_as_current_span(...) as span:` block, call `span.set_attribute(key, value)` before the block exits."
  - "Use `\"say-hello\"` as the span name and call `span.set_attribute(\"greeting.name\", name)` inside the `with` block."
---

A log line tells you *that* a function ran. It doesn't tell you how long it took, what called it, or which downstream work belonged to the same request. A **span** is the fundamental unit of timed work in OpenTelemetry: a named interval with a start time, an end time, and structured metadata.

```text
trace_id: 4bf92f3577b34da6a3ce929d0e0e4736   (shared by the whole request)
span_id:  00f067aa0ba902b7                   (unique to this unit of work)
name:     fetch-profile                      (low-cardinality operation name)
duration: |================ 18 ms ================|
attrs:    { "user.plan": "pro" }             (searchable context)
resource: { "service.name": "hello-otel" }   (who emitted it)
```

To create spans, you ask the OpenTelemetry API for a **tracer**, then wrap your work in `start_as_current_span`. Here is how an accounts service might trace a profile lookup:

```python
from opentelemetry import trace

# Name the tracer after your module or component (e.g. __name__).
tracer = trace.get_tracer("accounts")


def fetch_profile(plan: str) -> None:
    with tracer.start_as_current_span("fetch-profile") as span:
        span.set_attribute("user.plan", plan)
        # ... do the actual work ...
```

The `with` statement does three things for you:

1. Records the start timestamp and allocates a `trace_id` and `span_id`.
2. Makes this span the active span in context while the block runs.
3. Guarantees the span ends (and gets queued for export) when the block exits—even if an exception is raised.

Notice what is **missing** from the snippet above: there is no `TracerProvider`, no exporter URL, and no vendor SDK. The lab launches your script under `opentelemetry-instrument`, which reads `OTEL_*` environment variables and configures the global `TracerProvider` automatically—the exact same zero-code bootstrap pattern used in production.

### Common traps

- **Calling `start_span()` without ending it.** Unlike `start_as_current_span()`, `tracer.start_span("x")` does not end the span automatically. If you forget `span.end()`, the span sits in memory forever and is never exported. Stick to `with tracer.start_as_current_span(...)`.
- **Putting dynamic IDs in the span name.** Naming a span `fetch-profile-user-9912` creates thousands of unique span names and breaks latency charts. Keep the name generic (`fetch-profile`) and put the dynamic value in an attribute (`user.id = "9912"`).

> [!NOTE]
> Open the **Environment** tab under the editor to inspect `OTEL_SERVICE_NAME`, `OTEL_EXPORTER_OTLP_ENDPOINT`, and the other variables configuring the SDK for this run.

## Try it

In `starter.py`, update `greet` so that:

1. The span is named `say-hello` instead of `my-span`.
2. The span records a `greeting.name` attribute set to the `name` argument.

Press **Run** (`⌘ Enter`).

### What to look for

- **Traces tab**: Your `say-hello` span appears as soon as the Collector forwards it. Click it to inspect its `trace_id`, `span_id`, duration, and the `greeting.name` attribute in the detail panel.
- **Resource attributes**: Notice `service.name = hello-otel` is attached automatically from the environment.
- **Backends**: Shortly after the run, each enabled backend confirms it ingested the same trace and gives you a direct link to open it there.
