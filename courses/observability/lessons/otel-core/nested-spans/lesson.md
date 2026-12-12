---
title: Nested spans
summary: Build a parent/child tree so a trace shows where the time went.
kind: code
minutes: 6
concepts: [context, parent span, waterfall]
assumes: [Creating a span]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#start_as_current_span"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#get_tracer"
runtime:
  service: order-worker
checks:
  - id: root
    type: span
    title: A root span `process-order`
    where: {name: process-order, parent: root}
  - id: children
    type: span
    title: "`validate`, `charge` and `ship` are children of `process-order`"
    where: {name: "~^(validate|charge|ship)$", parent: process-order}
    count: {min: 3}
  - id: one-trace
    type: trace
    title: Everything is in a single trace
    spans: {min: 4}
    roots: 1
hints:
  - "Check when `process-order` exits in `starter.py` — its `with` block finishes before any `step(...)` call runs."
  - "Move the three `step(...)` calls inside the `with tracer.start_as_current_span(\"process-order\"):` block so `process-order` stays current."
  - "Delete `pass` and indent `step(\"validate\", ...)`, `step(\"charge\", ...)`, and `step(\"ship\", ...)` under `with tracer.start_as_current_span(\"process-order\"):`."
---

Knowing that a job took 300 ms is rarely actionable. You need to know *which step* ate 240 ms of it. A **trace** answers that by organizing spans into a parent/child tree, drawn in backends as a **waterfall**.

Compare what happens when spans run side-by-side as separate roots versus nested under a parent:

```text
Unnested (4 unrelated traces — different trace_id each):
  trace A: |process-order| (0 ms)
  trace B:   |== validate ==|
  trace C:                  |======== charge ========|
  trace D:                                           |=== ship ===|

Nested (1 trace — shared trace_id, children point to parent_span_id):
  trace A: |================== process-order ==================|
             |== validate ==|
                            |======== charge ========|
                                                     |=== ship ===|
```

### How nesting works without passing spans around

You do **not** have to thread a `parent_span` parameter through every function in your codebase. When you enter `with tracer.start_as_current_span(...)`, OpenTelemetry stores that span in Python's active **context** (`contextvars`). Any span started while that block is still open—even inside helper functions or other modules—automatically inherits the same `trace_id` and records the active span's `span_id` as its `parent_span_id`.

Here is how a reporting pipeline nests two helpers under a single root span:

```python
def load_rows() -> None:
    with tracer.start_as_current_span("load-rows"):
        ...


def render_pdf() -> None:
    with tracer.start_as_current_span("render-pdf"):
        ...


with tracer.start_as_current_span("build-report"):
    load_rows()    # parent_span_id -> build-report
    render_pdf()   # parent_span_id -> build-report
```

When `build-report` exits its `with` block, the context is restored to whatever was active before (in this case, no span).

### Common traps

- **Closing the parent `with` block too early.** If the parent block only wraps setup code and exits before the real work runs, the parent records ~0 ms and every subsequent step starts a brand-new root trace.
- **Using `start_span()` instead of `start_as_current_span()`.** `start_span()` creates a span *without* attaching it to the active context. Any inner spans started inside won't see it as their parent, leaving you with orphaned traces.
- **Manually passing `span` to helpers just for nesting.** You only need a reference to `span` if you want to set attributes or events on it; parent/child linking happens implicitly through context (on the same thread or `asyncio` task).

> [!TIP]
> A trace's entire tree structure comes from just three fields on every span: `trace_id`, `span_id`, and `parent_span_id`. A span with no `parent_span_id` is a **root span**.

## Try it

Open `starter.py`. Right now, `process-order` exits immediately (`pass`), so `validate`, `charge`, and `ship` each produce their own disconnected trace.

Restructure the code so all three steps execute inside `process-order` and belong to a single trace. Press **Run** (`⌘ Enter`).

### What to look for

- **Traces tab**: You should see **one** trace containing **4 spans** (not four separate 1-span traces).
- **Waterfall**: `process-order` spans the full elapsed time, with `validate`, `charge`, and `ship` indented beneath it in sequence.
- **Span details**: Click `charge` and compare its `parent_span_id` with the `span_id` of `process-order`—they match, and both share the exact same `trace_id`.
