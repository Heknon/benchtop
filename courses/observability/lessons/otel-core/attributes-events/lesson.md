---
title: Attributes and events
summary: Attach the context you'll want when debugging, and mark moments inside a span.
kind: code
minutes: 6
concepts: [attributes, span events]
assumes: [Creating a span]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#set_attribute"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#add_event"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#get_tracer"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#start_as_current_span"
runtime:
  service: cart-service
checks:
  - id: attrs
    type: span
    title: "`checkout` carries `app.user.id` and `app.cart.items`"
    where: {name: checkout, attributes: {app.user.id: "*", app.cart.items: {gte: 1}}}
  - id: number
    type: span
    title: "`app.cart.items` is a number, not a string"
    where: {name: checkout, attributes: {app.cart.items: {gte: 1}}}
  - id: event
    type: span
    title: "A `cart.validated` event is recorded on `checkout`"
    where: {name: checkout, events: [cart.validated]}
hints:
  - "Use `span.set_attribute(key, value)` for metadata about the whole span, and `span.add_event(name, attributes)` to mark a moment during execution."
  - "Set `app.user.id` and `app.cart.items` on `span` inside `checkout`, then call `span.add_event(\"cart.validated\", ...)` after the validation sleep."
  - "Pass `len(items)` as an integer (not `str(len(items))`): `span.set_attribute(\"app.cart.items\", len(items))` and `span.add_event(\"cart.validated\", {\"app.cart.items\": len(items)})`."
---

A waterfall with a slow bar tells you *where* time went, not *why*. Did checkout slow down for everyone, or only for carts with 20+ items? Did it stall before or after validation? That's the job of **attributes** and **events**.

Choosing the right primitive keeps traces clean and queryable:

| Primitive | What it represents | Example |
|---|---|---|
| **Attribute** | A key/value property of the entire span, used for filtering and grouping. | `app.tenant.id = "acme"`, `app.csv.rows = 1200` |
| **Event** | A timestamped, zero-duration milestone *inside* a span. | `schema.verified`, `cache.miss`, `retry.scheduled` |
| **Child span** | A distinct sub-operation whose own duration you want to measure. | `db.query`, `charge-card` |

Here is how a CSV importer attaches both attributes and an event to a single span:

```python
def import_csv(tenant_id: str, rows: list[dict]) -> None:
    with tracer.start_as_current_span("import-csv") as span:
        span.set_attribute("app.tenant.id", tenant_id)
        span.set_attribute("app.csv.rows", len(rows))  # int, not str

        validate_schema(rows)
        span.add_event("schema.verified", {"app.csv.rows": len(rows)})

        persist(rows)
```

### Naming and typing guidelines

- **Namespace custom keys with dots.** Prefix domain attributes with `app.` (or your team/product name), like `app.tenant.id`, so they never collide with OpenTelemetry's standard semantic conventions (`http.*`, `db.*`, `messaging.*`).
- **Keep types honest.** OpenTelemetry preserves strings, ints, floats, booleans, and homogeneous lists of those. If you stringify a number (`"42"`), backends treat it as text—breaking numeric filters (`>= 10`), histograms, and averages.
- **Put high-cardinality IDs on spans, not metrics.** User IDs, order IDs, and request IDs are great on spans (each span is already an individual record). Putting them on metric labels causes cardinality explosions.

### Common traps

- **Stringifying numeric attributes.** Writing `span.set_attribute("app.csv.rows", str(len(rows)))` silently turns a number into text. Pass `len(rows)` directly.
- **Creating a child span for an instant moment.** If something has no meaningful duration (a cache miss, a flag evaluation, a validation checkpoint), record an **event** instead of a 0 ms child span. It gives you the exact timestamp without cluttering the waterfall.
- **Dumping giant payloads into attributes.** Avoid attaching raw request bodies or full item lists; SDKs truncate or drop oversized attributes, and you risk leaking PII.

> [!NOTE]
> Events can carry their own small attribute dict (like `{"app.csv.rows": len(rows)}`). Those attributes stay scoped to the event rather than overwriting attributes on the parent span.

## Try it

In `starter.py`, instrument `checkout` so that:

1. The `checkout` span has `app.user.id` set to `user_id` and `app.cart.items` set to the integer count of `items`.
2. Right after the validation sleep, a `cart.validated` event is recorded on the span.

Press **Run** (`⌘ Enter`).

### What to look for

- **Attributes panel**: Click the `checkout` span in the **Traces** tab. Verify `app.user.id` is `"u-42"` and `app.cart.items` is `3` (numeric).
- **Events timeline**: Look for the `cart.validated` tick mark partway along the `checkout` bar (around 20 ms in) and expand the **Events** section to see its timestamp and attributes.
