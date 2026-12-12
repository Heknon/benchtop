---
title: Both sides of a call
summary: Instrument the price API as its own service and carry the trace across the call, so its box on the map becomes real.
kind: code
minutes: 8
concepts: [server span, service.name, resource, TracerProvider, context propagation, service map]
assumes: [Publishing to a queue]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/propagate/__init__.py#inject"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/propagate/__init__.py#extract"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#SpanKind"
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/resources/__init__.py#Resource"
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/trace/__init__.py#TracerProvider"
runtime:
  service: price-fetcher
checks:
  - id: solid
    type: map
    title: "`price-api` is an instrumented service: a solid arrow, called twice"
    edge: {from: price-fetcher, to: price-api, external: false, calls: 2}
  - id: server
    type: span
    title: "Each request is handled by a `server` span in `price-api`, under the caller's `GET`"
    where: {kind: server, service: price-api, parent: GET}
    count: {min: 2}
  - id: one-trace
    type: trace
    title: "One trace runs from `price-fetcher` into `price-api`"
    includes_services: [price-fetcher, price-api]
  - id: fx-still-external
    type: map
    title: "`fx-rates` stays an external dependency"
    edge: {from: price-fetcher, to: fx-rates, external: true}
hints:
  - "Two halves must connect: the client writes its active context into `headers`, and the server reads it back before starting its `SERVER` span."
  - "In `http_get` (TODO 1), call `propagate.inject(headers)` inside the `GET` span. In `price_api` (TODO 2), call `ctx = propagate.extract(headers)` and pass `context=ctx, kind=SpanKind.SERVER`."
  - "Use `api_tracer` (not `tracer`) inside `price_api`: `with api_tracer.start_as_current_span(\"GET /v1/quotes\", context=ctx, kind=SpanKind.SERVER):`."
---

So far, `price-api` has been a dashed box on the map—an uninstrumented dependency inferred only from your `CLIENT` spans. You can see how long `price-fetcher` waited, but nothing about what happened inside `price-api`.

To turn a dashed guess into a **solid** service-to-service edge, two things must happen:

```text
price-fetcher (tracer)                          price-api (api_tracer)
|========== GET (CLIENT) ==========|
   └─ propagate.inject(headers) ───(traceparent)──▶ ctx = propagate.extract(headers)
                                                    |==== GET /v1/quotes (SERVER) ====|
```

1. **The callee emits spans from its own `TracerProvider`.** A span's service identity comes from the `service.name` on its `TracerProvider`'s `Resource`—not from the tracer's name (`get_tracer(...)`) and not from `SpanKind.SERVER`. In production, `price-api` is a separate process configured with `OTEL_SERVICE_NAME=price-api`. Here, `starter.py` simulates that with `api_provider` / `api_tracer` and resets the active context inside `fake_network()` so the two sides share nothing except `headers`.
2. **Trace context crosses the call.** The client calls `propagate.inject(headers)` while its `CLIENT` span is current, writing a `traceparent` header. The server calls `propagate.extract(headers)` to recover that parent context and passes `context=ctx` when starting its `SERVER` span.

Here is the same two-sided pattern for a `checkout` service calling an `inventory` service's `/v1/stock` endpoint:

```python
# Client side (inside checkout's CLIENT span)
req_headers: dict[str, str] = {}
propagate.inject(req_headers)
send_request(url, req_headers)

# Server side (inside inventory's handler, using inventory_tracer)
ctx = propagate.extract(req_headers)
with inventory_tracer.start_as_current_span(
    "GET /v1/stock", context=ctx, kind=SpanKind.SERVER
) as span:
    span.set_attribute("http.request.method", "GET")
    span.set_attribute("http.route", "/v1/stock")
    ...
```

When a backend sees a `CLIENT` span in service A that is the parent of a `SERVER` span in service B, it draws a **solid** arrow from A to B—and the difference between their durations reveals the network/queue overhead between them. Keep `peer.service` on the client span; now that `price-api` names itself, the server's `service.name` takes precedence and both agree.

### Common traps

- **Using `tracer` instead of `api_tracer` in `price_api`.** That stamps the `SERVER` span with `service.name = price-fetcher`, making the service appear to call itself rather than `price-api`.
- **Calling `propagate.inject(headers)` outside the `CLIENT` span.** Injecting before `GET` starts encodes the wrong parent (`refresh prices`), breaking the `CLIENT → SERVER` pairing.
- **Extracting `ctx` but forgetting `context=ctx`.** Without passing `context=ctx` to `start_as_current_span(...)`, `price_api` ignores the header and starts a brand-new root trace.

> [!TIP]
> Notice how `fake_network()` temporarily attaches an empty `Context()`. That mirrors real distributed systems: a remote process never inherits your in-memory `contextvars`.

## Try it

1. Run `starter.py` first and check the **Map** tab: `price-api` is dashed.
2. **TODO 1** (`http_get`): inject the current trace context into `headers`.
3. **TODO 2** (`price_api`): extract the context from `headers` and wrap the handler in a `SpanKind.SERVER` span from `api_tracer`.
4. Press **Run** (`⌘ Enter`).

### What to look for

- **Map tab**: `price-fetcher → price-api` is now a **solid** arrow (`2×`), while `fx-rates` stays dashed (it remains an uninstrumented third party).
- **Traces tab**: One trace spans both services, with a `price-api` `SERVER` span nested neatly inside each `GET` `CLIENT` span—and a visible ~5 ms gap from `fake_network`.
- **Break it on purpose**: Comment out `propagate.inject(headers)` and run again. `price-api` still emits spans, but in separate disconnected traces—the exact failure mode the next lesson unpacks over real HTTP.
