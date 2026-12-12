---
title: Publishing to a queue
summary: Record a message send as a producer span, so the topic shows up on the map as a dependency.
kind: code
minutes: 6
concepts: [producer span, messaging semantic conventions, messaging.destination.name, service map]
assumes: [Naming dependencies, Span kind]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#SpanKind"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#start_as_current_span"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#get_tracer"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#set_attribute"
runtime:
  service: price-fetcher
checks:
  - id: topic
    type: map
    title: "The map shows `price-fetcher` → `price-updates`"
    edge: {from: price-fetcher, to: price-updates, external: true}
  - id: producer
    type: span
    title: "`send price-updates` is a `producer` span"
    where: {name: send price-updates, kind: producer}
  - id: conventions
    type: span
    title: It uses the messaging attribute names
    where:
      kind: producer
      attributes: {messaging.system: "*", messaging.destination.name: price-updates, messaging.operation.type: send}
  - id: no-custom
    type: span
    title: "No home-made `queue`, and no `peer.service` for a topic"
    where: {kind: producer, attributes_absent: [queue, topic, peer.service]}
hints:
  - "Publishing to a broker is asynchronous: use `SpanKind.PRODUCER` and the `{operation} {destination}` span-naming convention."
  - "Replace the custom `queue` key with the standard messaging attributes: `messaging.system`, `messaging.destination.name`, `messaging.operation.type`, and `messaging.operation.name`."
  - "Start the span as `tracer.start_as_current_span(\"send price-updates\", kind=SpanKind.PRODUCER)`, set `messaging.system` (e.g. `\"kafka\"`), `messaging.destination.name` (`\"price-updates\"`), `messaging.operation.type` (`\"send\"`), and `messaging.operation.name` (`\"send\"`), and remove `queue`."
---

After refreshing prices, `price-fetcher` broadcasts the result to a `price-updates` topic so downstream services can react. Right now `publish()` emits an `INTERNAL` span with a home-made `queue` attribute—meaning the service map has no idea messages ever leave the service.

Publishing a message is an outgoing dependency like HTTP, except the caller hands off the payload and moves on without waiting for a consumer to process it. That is what `SpanKind.PRODUCER` expresses:

```text
                  ┌── CLIENT ──▶ price-api       (sync request/response)
price-fetcher ────┼── CLIENT ──▶ fx-rates        (sync request/response)
                  └── PRODUCER ▶ price-updates   (async broker destination)
```

OpenTelemetry's **messaging semantic conventions** define how to name and annotate a publish span:

| Field | Convention | Example |
|---|---|---|
| Span kind | `SpanKind.PRODUCER` (the receiving side uses `SpanKind.CONSUMER`) | `SpanKind.PRODUCER` |
| Span name | `{operation} {destination}` | `send welcome-emails` |
| Broker | `messaging.system` (`kafka`, `rabbitmq`, `aws_sqs`, `gcp_pubsub`…) | `"rabbitmq"` |
| Topic / queue | `messaging.destination.name` | `"welcome-emails"` |
| Operation | `messaging.operation.type` (`send`, `create`, `receive`, `process`, `settle`) and `messaging.operation.name` (the client's verb) | `"send"` |

Here is how a signup service instruments publishing a job to a RabbitMQ queue:

```python
with tracer.start_as_current_span("send welcome-emails", kind=SpanKind.PRODUCER) as span:
    span.set_attribute("messaging.system", "rabbitmq")
    span.set_attribute("messaging.destination.name", "welcome-emails")
    span.set_attribute("messaging.operation.type", "send")
    span.set_attribute("messaging.operation.name", "send")
    broker.publish("welcome-emails", payload)
```

Backends render a `PRODUCER` span as an edge to the destination named by `messaging.destination.name`. Downstream consumers sit on the far side of that topic—in a later lesson you'll see how they extract context from message headers to continue the same trace.

### Common traps

- **Setting `peer.service` to the topic name.** A topic or queue is a broker destination, not a service. Name it with `messaging.destination.name` and leave `peer.service` off.
- **Using `SpanKind.CLIENT` for a fire-and-forget publish.** `CLIENT` implies a synchronous wait for a `SERVER` response; `PRODUCER` tells backends to treat this as asynchronous messaging.
- **Keeping custom `queue` or `topic` attributes.** Drop home-made duplicates once you add `messaging.destination.name`.

> [!NOTE]
> Older SDKs and docs sometimes format messaging span names backwards (`{destination} {operation}`, e.g. `welcome-emails publish`). Backends key off `messaging.destination.name` and `SpanKind.PRODUCER`, so the map stays consistent either way.

## Try it

1. Run `starter.py` first and check the **Map** tab: you'll see `price-api` and `fx-rates`, with nothing for `price-updates`.
2. Update `publish()` to emit a `SpanKind.PRODUCER` span named `send price-updates`, replacing `queue` with `messaging.system`, `messaging.destination.name`, `messaging.operation.type`, and `messaging.operation.name`.
3. Press **Run** (`⌘ Enter`).

### What to look for

- **Map tab**: A third edge appears: `price-fetcher` → `price-updates`.
- **Traces tab**: Inside `refresh prices`, the final child span now shows a `PRODUCER` badge, named `send price-updates`, carrying the standard `messaging.*` attributes.
