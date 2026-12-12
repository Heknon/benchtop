---
title: Semantic conventions
summary: Name things the way every backend already understands.
kind: code
minutes: 6
concepts: [semantic conventions, span kind, resource]
assumes: [Span attributes]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#SpanKind"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#start_as_current_span"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#get_tracer"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#set_attribute"
runtime: {service: price-fetcher}
checks:
- id: kind
  type: span
  title: The outgoing call is a `client` span named `GET`
  where: {name: GET, kind: client}
- id: semconv
  type: span
  title: It uses the standard HTTP attribute names
  where:
    name: GET
    attributes: {http.request.method: GET, url.full: '*', server.address: api.prices.example, http.response.status_code: 200}
- id: no-custom
  type: span
  title: No home-made duplicates (`method`, `url`, `status`)
  where:
    name: GET
    attributes_absent: [method, url, status]
hints:
  - "Update three things on the span: its name (the HTTP method), its `kind`, and its attribute keys."
  - "Pass `kind=SpanKind.CLIENT` to `start_as_current_span(\"GET\", ...)`, and swap the custom `method`, `url`, and `status` keys for the standard HTTP semantic convention keys."
  - "Set `http.request.method`, `url.full`, `server.address` (`\"api.prices.example\"`), and `http.response.status_code`, and remove `method`, `url`, and `status`."
---

If one team names an attribute `method`, another uses `http_method`, and a third uses `verb`, no shared dashboard, service map, or alert can work across services. **Semantic conventions** are OpenTelemetry's shared vocabulary for common protocols and runtimes—HTTP, databases, messaging, RPC, and cloud resources.

They standardize two things: a span's **kind**, and its **name + attribute keys**.

### Span kind: who is talking to whom

Every span has a `SpanKind` set at creation time (it cannot be changed later). It tells backends what role the span plays at process boundaries:

| Kind | Role | Example |
|---|---|---|
| `SERVER` | Handling an incoming synchronous request | API endpoint handling `POST /checkout` |
| `CLIENT` | Making an outgoing synchronous request and waiting | Calling a payment API or querying Postgres |
| `PRODUCER` | Publishing a message without waiting for processing | Enqueuing a job to Kafka or RabbitMQ |
| `CONSUMER` | Processing a message pulled from a queue/broker | Worker consuming from an `orders` topic |
| `INTERNAL` | Local work inside one process (the default) | Calculating a discount or parsing JSON |

Span kind unlocks three backend capabilities automatically:

```text
service-a: |============ CLIENT (45 ms) ============|   <-- caller's wait time
               └──── network / proxy / queue ────┐
service-b:       |====== SERVER (30 ms) ======|         <-- callee's work time
```

1. **Service maps**: Backends draw an edge for every `CLIENT` → `SERVER` pair.
2. **Network attribution**: A 45 ms `CLIENT` span wrapping a 30 ms `SERVER` span immediately points at 15 ms of network, DNS, TLS, or proxy overhead.
3. **Uninstrumented dependencies**: When you call a third-party API or managed database that emits no `SERVER` span, backends group your `CLIENT` spans by `server.address` and render an external dependency node. With `INTERNAL`, those calls vanish from dependency views.

### HTTP client attribute conventions

For an outgoing HTTP call, the conventions specify:

| Field | Convention |
|---|---|
| Span name | HTTP method (`GET`, `POST`, …) — short and low-cardinality |
| Span kind | `SpanKind.CLIENT` |
| Method | `http.request.method` |
| Target | `url.full`, `server.address` (and `server.port` if non-default) |
| Status | `http.response.status_code` (integer) |

Here is a parallel example for a shipping service calling an external label API:

```python
from opentelemetry.trace import SpanKind

endpoint = "https://api.shipping.example/v2/labels?format=pdf"
with tracer.start_as_current_span("POST", kind=SpanKind.CLIENT) as span:
    span.set_attribute("http.request.method", "POST")
    span.set_attribute("url.full", endpoint)
    span.set_attribute("server.address", "api.shipping.example")
    code = send_label_request(endpoint)
    span.set_attribute("http.response.status_code", code)
```

### Common traps

- **Leaving `kind` as default `INTERNAL`.** Even if all HTTP attributes are present, an `INTERNAL` span won't appear as an outgoing dependency on the service map.
- **Putting the full URL in the span name.** Naming the span `GET https://api.prices.example/v1/quotes?sku=TEL-001` creates a unique operation name per SKU. Keep the name as `GET` and put the URL in `url.full`.
- **Leaving home-made duplicates behind.** Remove `method`, `url`, and `status` once you adopt the standard keys so payloads stay clean.

> [!NOTE]
> Resource attributes like `service.name` follow semantic conventions too. Check the **Environment** tab to see how `OTEL_SERVICE_NAME` and `OTEL_RESOURCE_ATTRIBUTES` set them.

## Try it

1. First, press **Run** (`⌘ Enter`) on the untouched `starter.py` and open the **Map** tab. Notice `price-fetcher` stands alone—its `INTERNAL` span never tells the map it called another host.
2. Now update `starter.py` to emit a `SpanKind.CLIENT` span named `GET` with `http.request.method`, `url.full`, `server.address`, and `http.response.status_code`, and remove the custom `method`, `url`, and `status` keys. Run again.

### What to look for

- **Map tab**: `price-fetcher` now has a dashed arrow pointing to `api.prices.example` (dashed because that external API isn't instrumented—the map inferred it purely from `SpanKind.CLIENT` + `server.address`).
- **Traces tab**: The span displays a `CLIENT` badge and cleanly grouped HTTP attributes. (In real apps, auto-instrumentation for `requests`/`httpx` writes these spans for you—you'll see that two lessons from now.)
