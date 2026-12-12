---
title: Errors and span status
summary: Mark failed work as failed, and keep the exception, even when you handle it.
kind: code
minutes: 6
concepts: [span status, record_exception]
assumes: [Creating a span]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/status.py#Status"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/status.py#StatusCode"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#record_exception"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#set_status"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#get_tracer"
runtime: {service: payments-worker}
checks:
- {id: clean-exit, type: exit, title: The program handles the failure and exits cleanly}
- id: failed
  type: span
  title: The declined charge is a `charge-card` span with status `error`
  where: {name: charge-card, status: error}
  count: 1
- id: exception
  type: span
  title: The exception is recorded on that span
  where: {name: charge-card, status: error, exception: true}
- id: others
  type: span
  title: The two successful charges are not marked as errors
  where:
    name: charge-card
    status: [unset, ok]
  count: 2
hints:
  - "When you catch an exception inside a span, the SDK never sees it escape—so you must both attach the exception and update the span's status yourself."
  - "Inside the `except CardDeclined as e:` block, call `span.record_exception(...)` and `span.set_status(...)` using `Status` and `StatusCode` (already imported)."
  - "Add `span.record_exception(e)` and `span.set_status(Status(StatusCode.ERROR, str(e)))` inside the `except` block."
---

If an unhandled exception escapes a `with tracer.start_as_current_span(...)` block, the SDK catches it on the way out, attaches the stack trace, marks the span `ERROR`, and re-raises it.

In production, though, you rarely let exceptions crash the process. You catch them—to return a clean HTTP response, log and continue a batch loop, or fall back to a default. The moment you swallow an exception inside the `with` block, the SDK assumes everything succeeded:

```text
Exception escapes `with` block:
  SDK intercepts ─▶ records "exception" event + sets status = ERROR ─▶ re-raises

Exception caught silently inside `with` block:
  Your `except` handles it ─▶ `with` exits normally ─▶ status stays UNSET (looks green!)

Exception caught AND reported on the span:
  Your `except` calls record_exception + set_status(ERROR) ─▶ process continues, trace shows red
```

### The three span statuses

| Status | Meaning | When to use it |
|---|---|---|
| `UNSET` | Default ("no opinion"); backends treat it as healthy. | Leave normal, successful spans here. |
| `ERROR` | This operation failed. | Set whenever the span's work failed—even if you handled the exception. |
| `OK` | Explicitly successful; overrides a lower layer's error. | Rarely needed. Use when application code decides a library error wasn't a real failure (e.g. an expected cache miss). |

Here is how a webhook dispatcher records a handled timeout without crashing the worker loop:

```python
from opentelemetry.trace import Status, StatusCode

with tracer.start_as_current_span("deliver-webhook") as span:
    try:
        post_webhook(target_url, payload)
    except DeliveryTimeout as exc:
        span.record_exception(exc)
        span.set_status(Status(StatusCode.ERROR, str(exc)))
```

Both calls have distinct jobs:

- `span.record_exception(exc)` appends a structured `exception` **event** containing `exception.type`, `exception.message`, and `exception.stacktrace`. It does **not** change the span's status.
- `span.set_status(Status(StatusCode.ERROR, str(exc)))` flips the span's status to `ERROR` with a short description so backends flag it in red and count it in error-rate metrics.

### Common traps

- **Calling `record_exception()` without `set_status(ERROR)`.** The stack trace appears under Events, yet the span remains `UNSET` (green) and error-rate alerts miss it completely.
- **Setting `StatusCode.OK` on every successful span.** Leaving healthy spans `UNSET` is the OpenTelemetry convention; `OK` is reserved for explicitly overriding an error.
- **Re-raising *and* manually recording.** If you re-raise the exception out of the `with` block, the SDK will already record it for you—manual recording is for exceptions you handle.

> [!NOTE]
> Backends drive error-rate charts and red badges directly from span status. Elastic marks the transaction as failed; Jaeger highlights the failing span and trace in red.

## Try it

In `starter.py`, the loop processes three cards and card `4242-0002` raises `CardDeclined`. The `except` block catches it so the program exits cleanly, but the declined span currently looks identical to the two successful ones.

Update the `except` block to record the exception and mark that span's status as `ERROR`. Press **Run** (`⌘ Enter`).

### What to look for

- **Traces tab**: Three `charge-card` spans appear. Two stay healthy (`UNSET`), and the declined one is highlighted as an **error**.
- **Events & Status**: Click the failing `charge-card` span to inspect its `ERROR` status description and the attached `exception` event with `CardDeclined` and its stack trace.
