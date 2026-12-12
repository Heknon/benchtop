---
title: Propagating through a queue
summary: Carry trace context inside a message so the consumer continues the producer's trace.
kind: code
minutes: 7
concepts: [producer, consumer, carrier, extract]
assumes: [Propagating context over HTTP, Publishing to a queue]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/context/context.py#Context"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#SpanKind"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#start_as_current_span"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/propagate/__init__.py#inject"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/propagate/__init__.py#extract"
runtime:
  service: order-pipeline
checks:
  - id: producer
    type: span
    title: "`send orders` is a `producer` span"
    where: {name: send orders, kind: producer}
  - id: consumer
    type: span
    title: "`process orders` is a `consumer` span whose parent is `send orders`"
    where: {name: process orders, kind: consumer, parent: send orders}
    count: 3
hints:
  - "Trace context only crosses the queue if the producer writes it into each message and the consumer reads it back."
  - "Inside the producer span, call `propagate.inject(message[\"headers\"])`. On the consumer side, call `ctx = propagate.extract(message[\"headers\"])` before starting the span."
  - "Pass the extracted context to `tracer.start_as_current_span(\"process orders\", context=ctx, kind=SpanKind.CONSUMER)` so the consumer span becomes a child of `send orders`."
---

When an API service drops a message onto Kafka, RabbitMQ, or SQS and returns `202 Accepted`, the HTTP request is over. If the worker consuming that message starts a fresh root trace, you end up with two disconnected waterfalls: you can't see which API call triggered a failed job, or how long the message sat waiting in the queue.

Message brokers don't have HTTP headers, but they almost all support **message headers** or **attributes** — a plain key/value map carried alongside the payload. That map is your propagation **carrier**:

```text
Producer process                  Broker (Kafka / SQS)             Consumer process
┌──────────────────────┐          ┌───────────────────────┐        ┌────────────────────────┐
│ send thumbnails      │  inject  │ headers:              │extract │ process thumbnails     │
│ kind: PRODUCER       │ ───────► │  traceparent: 00-...  │──────► │ kind: CONSUMER         │
│ trace_id: 4bf9...    │          │ body: {"img": "a.png"}│        │ parent: send thumbnails│
└──────────────────────┘          └───────────────────────┘        └────────────────────────┘
```

The API is identical to HTTP propagation, just using the message's header dict instead of HTTP headers:

```python
# Producer: serialize the active span's context into message headers
with tracer.start_as_current_span("send thumbnails", kind=SpanKind.PRODUCER):
    msg = {"headers": {}, "body": {"image_id": "img-42"}}
    propagate.inject(msg["headers"])
    broker.publish(msg)

# Consumer: later, in another process with an empty active context
ctx = propagate.extract(msg["headers"])
with tracer.start_as_current_span("process thumbnails", context=ctx, kind=SpanKind.CONSUMER):
    resize_image(msg["body"]["image_id"])
```

`propagate.extract()` parses `traceparent` (and any other configured headers) into a `Context` object. Passing `context=ctx` to `start_as_current_span()` links the consumer span directly under the producer span instead of starting a brand-new trace.

> [!TIP]
> Follow the messaging semantic convention `{operation} {destination}` for span names (`send thumbnails` on the producer, `process thumbnails` on the consumer) alongside `messaging.destination.name`. Backends use that pair to draw the queue node between services in a service map.

### Common traps

- **Injecting outside the producer span.** `propagate.inject()` writes whichever span is *currently active*. Call it before entering the `with` block (or after exiting) and the headers stay empty.
- **Extracting without passing `context=ctx`.** `propagate.extract()` only returns a `Context`; it does not activate it. Without `context=ctx` on `start_as_current_span()`, the consumer still creates an orphaned root trace.
- **Batch consumers.** Parent-child propagation fits 1-to-1 message processing. If one consumer span processes a batch of 50 messages from different producers, use **span links** instead of a single parent.

## Try it

The starter uses an in-memory list to simulate a broker (serializing each message to JSON) and clears the active context in `consume()` to mimic a separate worker process.

1. Inject the active trace context into `message["headers"]` before each message is queued.
2. Extract that context in `consume()` and pass it when starting each `process orders` span.

### What to look for

Open the **Traces** tab after running. Instead of four separate traces (one producer and three orphaned consumers), you should see **one trace** rooted at `send orders` (`PRODUCER`) with all three `process orders` (`CONSUMER`) spans nested underneath it.
