---
title: Correlating logs with traces
summary: Log inside spans so every line carries a trace id, and jump between the two.
kind: code
minutes: 5
concepts: [log correlation, trace_id, span_id]
assumes: [Structured logs, Creating a span]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#start_as_current_span"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/status.py#Status"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/status.py#StatusCode"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#get_tracer"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#set_attribute"
runtime: {service: refund-service}
checks:
- id: correlated
  type: log
  title: Every log record carries a trace id and span id
  correlated: true
  count: {min: 3}
  in_span: refund
- id: all
  type: log
  title: No log record is left without trace context
  correlated: false
  count: {max: 0}
- {id: error-linked, type: log, title: The failure is logged at ERROR inside the failing span, severity: ERROR, correlated: true,
  in_span: refund}
hints:
  - "OpenTelemetry only attaches `trace_id` and `span_id` to a log record if a span is *active* when `log.info` or `log.error` runs."
  - "Look at the indentation in the `for` loop: both `log.info(\"refund requested\", ...)` and `if not ok: log.error(...)` execute outside the `with tracer.start_as_current_span(\"refund\")` block."
  - "Move both the `log.info` call and the `if not ok:` block inside the `with` block so every log is emitted while `refund` is active."
---

Finding an `ERROR` log line during an outage is only half the puzzle. If that line isn't linked to a trace, you're stuck comparing timestamps across three services to guess which upstream request triggered it and what happened right before it failed.

When you emit a log while a span is **active**, OpenTelemetry's logging bridge automatically reads the current `Context` and stamps the log record with that span's `trace_id` and `span_id`. No extra arguments or manual formatting required:

```text
with tracer.start_as_current_span("create-label"):   # active: trace_id=a1b2, span_id=c3d4
  │
  ├── log.info("label requested")  ──► LogRecord { body, attrs, trace_id=a1b2, span_id=c3d4 }
  │
[span ends — context popped]
  │
  └── log.error("carrier timeout") ──► LogRecord { body, attrs, trace_id=none, span_id=none }
```

The only requirement is **scope**: log *inside* the span's `with` block, not before it starts or after it exits:

```python
with tracer.start_as_current_span("create-label") as span:
    span.set_attribute("app.shipment.id", shipment_id)
    log.info("label requested", extra={"app.shipment.id": shipment_id})  # correlated
    if not ok:
        log.error("carrier timeout", extra={"app.shipment.id": shipment_id})  # correlated

# Logging here runs with no active span → orphaned log, no trace_id
```

> [!TIP]
> Correlation works in both directions in observability backends (Elastic, Grafana, and Signal Lab): click a `trace_id` on an `ERROR` log to open its waterfall, or open a trace and inspect every log emitted during a specific span.

### Common traps

- **Logging in an `except` block outside the `with` statement.** If you wrap `with tracer.start_as_current_span(...):` inside a `try` and log the error in the outer `except`, the span has already ended before `log.error()` runs — your most important log line loses its `trace_id`. Put `try` / `except` *inside* the `with` block.
- **Logging a "starting work" line right before opening the span.** That line gets emitted without trace context and disappears when you filter logs by `trace_id`.
- **Manually injecting `trace_id` into `extra`.** The OpenTelemetry logging handler populates the structured `trace_id` and `span_id` fields on the OTLP `LogRecord` automatically; you don't need to copy them into `extra` yourself.

## Try it

Run the starter **as-is** and open the **Logs** tab — all three log records appear without any trace link because they run outside the `refund` span.

1. Move `log.info("refund requested", ...)` inside `with tracer.start_as_current_span("refund")`.
2. Move the `if not ok:` check and its `log.error(...)` call inside the same `with` block.

### What to look for

In the **Logs** tab, every log line (including the `ERROR` record) should now display a clickable trace ID. Click it to jump straight to the exact `refund` span in the **Traces** tab.
