---
title: Baggage
summary: Carry business context, like a tenant id, alongside the trace to every service downstream.
kind: code
minutes: 6
concepts: [baggage, context]
assumes: [Context propagation]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/context/__init__.py#attach"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/baggage/__init__.py#get_baggage"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/baggage/__init__.py#set_baggage"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/context/__init__.py#detach"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#set_attribute"
runtime: {service: tenant-api}
checks:
- id: tagged
  type: span
  title: '`apply-discount` records the `acme` tenant from that request''s baggage'
  where:
    name: apply-discount
    attributes: {app.tenant.id: acme}
  count: 1
- id: tagged-globex
  type: span
  title: …and the `globex` tenant from the next request's
  where:
    name: apply-discount
    attributes: {app.tenant.id: globex}
  count: 1
- {id: header, type: output, title: The outgoing headers include a `baggage` header, contains: baggage}
hints:
  - "`baggage.set_baggage(...)` returns a new `Context` — attach it with `context.attach(ctx)` and detach it in a `finally` block so tenants don't leak across requests."
  - "Around `handle_request()`, attach `baggage.set_baggage(\"app.tenant.id\", tenant)` and store the returned token for `context.detach(token)`."
  - "Inside `apply_discount()`, read `tenant = baggage.get_baggage(\"app.tenant.id\")` and record it with `span.set_attribute(\"app.tenant.id\", str(tenant))`."
---

Your API gateway knows which customer or region a request belongs to, and a helper five function calls (or three services) downstream needs that value on its spans. Threading `tenant_id` or `region` through every function signature and RPC schema just for observability is tedious and brittle.

**Baggage** solves this by carrying key/value pairs inside the active OpenTelemetry `Context`, riding alongside `traceparent` in a standard W3C `baggage` header whenever you call `propagate.inject()`.

```text
Edge handler                          Downstream function / service
set_baggage("app.region", "eu-west")  get_baggage("app.region") ──► "eu-west"
token = context.attach(ctx)                  │
     │                                       ▼ (explicit copy)
     ├──► traceparent: 00-...         span.set_attribute("app.region", "eu-west")
     └──► baggage: app.region=eu-west
```

Because `Context` is immutable, `set_baggage()` returns a *new* context that you must attach — and detach when the request finishes:

```python
from opentelemetry import baggage, context, trace

tracer = trace.get_tracer("billing")

def charge_card() -> None:
    with tracer.start_as_current_span("charge-card") as span:
        region = baggage.get_baggage("app.region")
        if region:
            span.set_attribute("app.region", str(region))

def handle_checkout(region: str) -> None:
    ctx = baggage.set_baggage("app.region", region)
    token = context.attach(ctx)
    try:
        charge_card()  # sees app.region without a parameter; outgoing RPCs get the header
    finally:
        context.detach(token)
```

Notice the explicit `span.set_attribute(...)` call. Baggage is **context**, not telemetry — the SDK will never copy baggage keys onto spans automatically, because you usually only want specific keys on specific spans.

> [!WARNING]
> Baggage is injected into **every** outgoing request that uses `propagate.inject()`, including calls to third-party APIs. Never put secrets, auth tokens, or PII in baggage, and keep the payload small.

### Common traps

- **Calling `set_baggage()` without `context.attach()`.** `baggage.set_baggage()` does not mutate the current context; ignoring its return value means downstream code sees `None`.
- **Forgetting `context.detach(token)` in a `finally` block.** If a worker thread or loop handles multiple requests and you don't detach, the first customer's baggage leaks into the next customer's request.
- **Expecting baggage to show up in your trace UI automatically.** Unless you read it with `baggage.get_baggage()` and attach it as an attribute (or wire a custom `SpanProcessor`), baggage stays invisible in exported spans.

## Try it

The starter runs two requests in a loop, one for `acme` and one for `globex`, and prints the outgoing headers produced by `propagate.inject()`.

1. Attach `app.tenant.id` to baggage for the duration of each request, detaching it cleanly in a `finally` block.
2. Inside `apply_discount()`, read `app.tenant.id` from baggage and record it as a span attribute.

### What to look for

- In **Output**, each `downstream headers:` line should contain both `traceparent` and `baggage` (showing `app.tenant.id=acme`, then `app.tenant.id=globex`).
- In **Traces**, open each trace and inspect `apply-discount` — each span should carry its own tenant attribute with no bleed-over between requests.
