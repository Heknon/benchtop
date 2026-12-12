---
title: Auto-instrumentation
summary: Get spans for HTTP calls, frameworks and databases without writing them, then add your own on top.
kind: code
minutes: 6
concepts: [auto-instrumentation, client spans, distributed trace]
assumes: [Nested spans]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#start_as_current_span"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#get_tracer"
runtime:
  service: catalog-browser
checks:
  - id: root
    type: span
    title: A root span `browse-catalog`
    where: {name: browse-catalog, parent: root}
  - id: client
    type: span
    title: The `requests` call appears as a `client` span inside it
    where: {kind: client, parent: browse-catalog, attributes: {http.request.method: GET}}
  - id: distributed
    type: trace
    title: The trace continues into the shop's `storefront` and `inventory` services
    services: {min: 3}
    includes_services: [storefront, inventory]
hints:
  - "You do not need to create the HTTP `CLIENT` span yourself—`opentelemetry-instrument` already patches `requests`."
  - "Wrap the `requests.get(...)` call inside a `with tracer.start_as_current_span(...)` block so the auto-generated HTTP span becomes its child."
  - "Wrap `products = requests.get(...)` in `with tracer.start_as_current_span(\"browse-catalog\"):`."
---

Writing `SpanKind.CLIENT` spans and HTTP attributes by hand for every network call would bury your application in boilerplate. In practice, you almost never do that.

When your process starts under `opentelemetry-instrument`, OpenTelemetry scans your installed libraries—`requests`, `httpx`, FastAPI, Flask, Django, SQLAlchemy, psycopg, Redis, and dozens more—and automatically wraps them with instrumentation. Every outgoing call and incoming route then gets two things for free:

1. **Standards-compliant spans** with the right `SpanKind` (`CLIENT`/`SERVER`) and semantic convention attributes (`http.request.method`, `url.full`, `http.response.status_code`, `db.system`, etc.).
2. **Automatic context propagation**: the HTTP client injects a `traceparent` header on the way out, and the receiving web framework extracts it on the way in, stitching multiple services into one distributed trace.

### Combining auto and manual spans

Auto-instrumentation only knows about **plumbing** (HTTP, SQL, RPC). It has no idea what *business operation* triggered those calls. You still add lightweight manual spans for domain steps—and because they share the same active context, the auto-generated spans automatically nest underneath yours:

```text
catalog-browser: |=============== browse-catalog (manual) ===============|
catalog-browser:   |============= GET (auto: requests CLIENT) =========|
storefront:          |========== GET /api/products (auto: SERVER) ====|
storefront:            |======== GET (auto: httpx CLIENT) ==========|
inventory:               |====== GET /items (auto: SERVER) =======|
```

Here is how a billing sync job mixes a manual domain span with an auto-instrumented `requests` call:

```python
with tracer.start_as_current_span("sync-invoices"):
    # requests is already patched; this creates a child CLIENT span
    # and propagates trace context to the billing service automatically.
    resp = requests.post(f"{BILLING_URL}/api/sync", timeout=5)
    resp.raise_for_status()
```

### Common traps

- **Manually creating a `CLIENT` span around `requests.get(...)`.** That produces two stacked HTTP spans for one request. Let auto-instrumentation own the protocol span and name your manual span after the business step (`browse-catalog`).
- **Starting your manual span *after* the HTTP call.** If `requests.get(...)` runs outside the `with` block, the HTTP call starts its own root trace instead of nesting under your business span.
- **Expecting auto-instrumentation to explain business logic.** Framework spans tell you `POST /checkout` was slow; manual spans tell you whether it was `apply-coupon` or `recalculate-tax`.

> [!TIP]
> This lab runs the **Signal Shop** microservices (`storefront`, `checkout`, `inventory`, `payments`), all auto-instrumented and reachable at `os.environ["SHOP_URL"]`.

## Try it

In `starter.py`, `requests.get(f"{SHOP_URL}/api/products", ...)` already produces an auto-instrumented `CLIENT` span and calls into Signal Shop. Wrap that call in a root span named `browse-catalog`, then press **Run** (`⌘ Enter`).

### What to look for

- **Traces tab**: One distributed trace spanning **3 services** (`catalog-browser` → `storefront` → `inventory`). Your manual `browse-catalog` span is the root, with the auto-generated `GET` client span directly beneath it.
- **Map tab**: `catalog-browser` now appears on the live service map with solid arrows flowing into `storefront` and on to `inventory`.
- **Backends**: Click the backend link in the span detail panel to view the exact same multi-service waterfall in Jaeger or Elastic.
