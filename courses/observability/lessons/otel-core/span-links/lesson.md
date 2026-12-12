---
title: Span links
summary: Connect work that's related but isn't a parent and child, like a batch job processing many requests.
kind: code
minutes: 6
concepts: [span links, batch processing]
assumes: [Nested spans]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#Link"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#start_as_current_span"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#get_span_context"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#get_tracer"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#set_attribute"
runtime:
  service: batch-worker
checks:
  - id: producers
    type: span
    title: Three `enqueue` spans, each in its own trace
    where: {name: enqueue, parent: root}
    count: 3
  - id: links
    type: span
    title: "`process-batch` links to all three"
    where: {name: process-batch, links: {min: 3}}
hints:
  - "Inside the `enqueue` loop, capture each span's immutable `SpanContext` before the `with` block exits."
  - "Append `span.get_span_context()` to `contexts`, then wrap each context in `trace.Link(ctx)`."
  - "Pass `links=[trace.Link(ctx) for ctx in contexts]` as a keyword argument to `tracer.start_as_current_span(\"process-batch\", links=links)`."
---

Parent/child nesting works when **one** operation causes another. Real systems regularly hit shapes where a single parent does not fit:

- **Batching**: A worker drains 50 messages originating from 50 different user requests in one database write.
- **Fan-in / aggregation**: A scheduled rollup job summarizes work triggered by dozens of earlier API calls.
- **Retries or deferred work**: A retry starts a fresh trace so the original waterfall doesn't stretch across hours, yet you still want a jump link back to the failed attempt.

Every span has at most **one** parent, but it can carry any number of **links**. A link points to another span's `SpanContext` (`trace_id` + `span_id`), usually in a completely different trace, recording *this work is causally related to that work*:

```text
trace A:  [ enqueue (o-1) ] ──────┐
trace B:  [ enqueue (o-2) ] ──────┼──(links)──▶ trace D: [ process-batch ]
trace C:  [ enqueue (o-3) ] ──────┘
```

Here is how a metrics aggregator collects contexts from incoming ingestion spans and links them onto a periodic flush span:

```python
pending_contexts = []
for metric in incoming:
    with tracer.start_as_current_span("ingest-point") as span:
        pending_contexts.append(span.get_span_context())

links = [trace.Link(ctx, {"app.reason": "windowed"}) for ctx in pending_contexts]
with tracer.start_as_current_span("flush-window", links=links):
    write_batch(incoming)
```

Notice that `links` is passed when the span **starts**. That timing matters: head-based samplers make their keep/drop decision at span creation and can only inspect links supplied up front. (Python also provides `span.add_link()` for links discovered mid-span, but samplers never see those.)

### Common traps

- **Passing the `Span` object instead of its `SpanContext`.** `trace.Link(...)` expects `span.get_span_context()`, not `span` itself.
- **Forcing a batch to be a child of one random producer.** Making `process-batch` a child of `o-1` hides `o-2` and `o-3` and makes `o-1`'s trace look artificially slow while it waits for the batch.
- **Using `span.add_link()` when you already have the contexts.** Always prefer `start_as_current_span(..., links=links)` when the contexts are known before the span begins.

> [!TIP]
> Links can carry a small attribute dict (like `{"app.reason": "batched"}`) to explain *why* two spans are connected when a span has multiple kinds of links.

## Try it

In `starter.py`, each `enqueue` call runs in its own root trace. Capture each span's context inside the loop, then create `trace.Link` objects and pass them to `process-batch` when it starts.

Press **Run** (`⌘ Enter`).

### What to look for

- **Traces tab**: Four separate traces appear—three individual `enqueue` traces and one `process-batch` trace.
- **Links panel**: Click `process-batch`. You'll see a link indicator on the span and a **Links** section in the detail panel listing all three upstream `trace_id` / `span_id` pairs so you can jump straight to any triggering `enqueue` trace.
