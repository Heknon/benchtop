---
title: Propagating context over HTTP
summary: See how a trace breaks at a process boundary, then fix it with the traceparent header.
kind: code
minutes: 7
concepts: [context propagation, traceparent, W3C Trace Context]
assumes: [Nested spans, Span kind]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/propagate/__init__.py#inject"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#SpanKind"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#get_tracer"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#start_as_current_span"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#set_attribute"
runtime:
  service: price-checker
checks:
  - id: client
    type: span
    title: A `client` span `GET` for the outgoing request
    where: {name: GET, kind: client}
  - id: one-trace
    type: trace
    title: "`storefront` continues the same trace"
    services: {min: 2}
    includes_services: [storefront]
hints:
  - "Run `starter.py` and check `sent headers` in the output—only `accept` is sent, so `storefront` has no idea a trace is already active."
  - "Inside the `GET` `CLIENT` span, call `propagate.inject(headers)` before `urllib.request.urlopen(...)` runs."
  - "Add `propagate.inject(headers)` right after `headers = {\"accept\": \"application/json\"}` (`propagate` is already imported)."
---

A span's `trace_id` and `span_id` live in local process memory (`contextvars`). The instant your service sends an HTTP request over a socket to another process, that in-memory context stays behind. Unless the outgoing request carries it in HTTP headers, the receiving service starts a brand-new root trace—splitting one user request into disconnected islands.

OpenTelemetry standardizes this header with **W3C Trace Context** (`traceparent`):

```text
traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01
             │  │                                │                │
             │  │                                │                └─ trace-flags (01 = sampled)
             │  │                                └─ parent-id (8-byte hex span_id)
             │  └─ trace-id (16-byte hex, shared across all services)
             └─ version (always 00)
```

### Carriers and propagators

Auto-instrumented clients like `requests` and `httpx` inject `traceparent` behind the scenes. Python's standard-library `urllib` is **not** auto-instrumented here, which lets you wire up the mechanism directly.

OpenTelemetry's `propagate.inject(carrier)` takes any mutable dict-like **carrier** (such as your outgoing HTTP headers) and writes the active span's context into it. On the receiving side, the server's framework instrumentation calls `propagate.extract(request.headers)` and parents its `SERVER` span to yours.

Here is how a service using Python's `http.client` propagates context to an instrumented billing API:

```python
from opentelemetry import propagate
from opentelemetry.trace import SpanKind

with tracer.start_as_current_span("POST", kind=SpanKind.CLIENT) as span:
    req_headers = {"content-type": "application/json"}
    propagate.inject(req_headers)  # adds "traceparent": "00-<trace>-<span>-01"
    conn.request("POST", "/v1/charge", body=payload, headers=req_headers)
```

### Common traps

- **Calling `propagate.inject(headers)` *before* entering the `CLIENT` span.** With no active span in context, `inject()` writes nothing and the remote service still starts a disconnected trace.
- **Injecting into one dict and passing a different dict to the HTTP request.** Make sure the exact `headers` dict you pass to `propagate.inject()` is the one sent over the wire.
- **Mismatched propagator formats across services.** If a legacy service only speaks Zipkin `b3` or Jaeger headers while your service sends W3C `traceparent`, traces break at that hop.

> [!NOTE]
> The active propagator format is controlled by `OTEL_PROPAGATORS` (default: `tracecontext,baggage`). Check the **Environment** tab to see what this lab uses.

## Try it

1. Run `starter.py` untouched first. Look at the console output (`sent headers` has no `traceparent`) and the **Traces** tab: you get **two separate traces**—one for `price-checker` and an unrelated one starting at `storefront`.
2. Add `propagate.inject(headers)` inside the `GET` client span before `urllib.request.urlopen(...)` executes, then press **Run** (`⌘ Enter`).

### What to look for

- **Console output**: `sent headers` now contains `'traceparent': '00-...-...-01'`.
- **Traces tab**: The two disconnected traces merge into **one** distributed trace spanning `price-checker` → `storefront` → `inventory`, with `storefront`'s `SERVER` span nested directly under your `GET` `CLIENT` span.
- **Map tab**: A solid edge connects `price-checker` directly into `storefront` and onward to `inventory`.
