---
title: Review an over-instrumented handler
summary: Cut a checkout handler's telemetry down to what answers real questions, and take the card number out.
kind: code
minutes: 12
concepts: [telemetry review, duplicate signals, span granularity, PII, cardinality, telemetry budget]
assumes: [Spans, Metrics, Structured logs, Span status and exceptions]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#record_exception"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#set_status"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/status.py#Status"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#get_tracer"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/__init__.py#get_meter"
runtime: {service: checkout-service}
checks:
- id: checkout-span
  type: span
  title: One root `checkout` span per order, with the item count in `app.cart.items`
  where:
    name: checkout
    parent: root
    attributes:
      app.cart.items: {gte: 1}
  count: 12
- id: declined
  type: span
  title: Each declined order's `checkout` span has status `error` and the exception
  where: {name: checkout, status: error, exception: true}
  count: 3
- id: no-item-spans
  type: span
  title: No span per cart item
  where: {name: add item}
  count: {max: 0}
- id: no-card-span
  type: span
  title: No span carries the card number
  where:
    attributes: {app.card.number: '*'}
  count: {max: 0}
- {id: no-card-log, type: log, title: 'No log record carries a card number, in its message or its attributes', forbid_pattern: '(?<!\d)\d{13,16}(?!\d)',
  forbid_hint: 'Card numbers must not leave the process: not in messages, not in attributes.'}
- id: orders-metric
  type: metric
  title: '`orders` counts checkouts by `outcome`, not by user'
  name: orders
  instrument: counter
  attributes: [outcome]
  attributes_absent: [app.user.id]
  absent_hint: A user id gives every customer their own time series. It's already on the span.
- {id: no-failures-metric, type: metric, title: The duplicate `checkout.failures` counter is gone, name: checkout.failures,
  absent: true, absent_hint: 'It repeats `orders{outcome="failed"}`. Two metrics for one fact drift apart.'}
- {id: no-started-metric, type: metric, title: '`service.started` is a log line, not a counter', name: service.started, absent: true,
  absent_hint: 'A start-up is an event that happens once: log it.'}
- id: declines-not-errors
  type: log
  title: A declined card is not logged at ERROR
  severity: ERROR
  count: {max: 0}
- id: budget
  type: budget
  title: 'Within budget: 24 spans, 3 series, 4 log records'
  spans: {max: 24}
  series: {max: 3}
  logs: {max: 4}
  hint: Look for signals that repeat what another signal already says.
hints:
  - "Start with the noisy loop and PII: remove the per-item child span, compute the cart total and item count in plain Python, set `app.cart.items` on the `checkout` span, and strip `app.card.number` everywhere."
  - "Next, fix the metrics: delete `checkout.failures` (it duplicates `orders{outcome=\"declined\"}`), remove `app.user.id` from `orders` so cardinality stays bounded, and replace the one-shot `service.started` counter with a single `log.info(...)`."
  - "Finally, trim duplicate logs: keep `span.record_exception(e)` and `span.set_status(...)` on declined checkouts, and delete `log.exception(...)` along with both per-request `log.info(...)` calls."
---

Telemetry rots in one direction: it only ever grows. During an incident, someone adds a debug `log.info` to trace a request. A month later, someone else adds a second failure counter for a dashboard, and a third engineer wraps an inner loop in child spans. Every PR looks harmless in isolation. Six months later, your telemetry bill rivals your compute bill, metric queries time out from unbounded cardinality, and a raw credit card number is sitting in your log archive.

The starter code is a checkout handler after a few months of that drift. It works, and nothing is missing—in fact, it says the same things two or three times in the wrong signals. Your job is to cut it down to a lean, defensible telemetry budget without losing a single engineering answer.

## Before vs. after: what one order should emit

```text
BEFORE (per order)                        AFTER (per order)
├── checkout (span + raw card number!)    ├── checkout (span: user.id, cart.items)
│   ├── add item (span) × 2..5            │   └── charge (CLIENT span: server.address)
│   └── charge (CLIENT span)              └── orders{outcome}  (2 series total)
├── log.info "started ... card ..."
├── log.info "finished in span ..."       (plus 1 startup INFO log for the process)
├── log.exception (on decline, at ERROR)
├── orders{outcome, app.user.id}
└── checkout.failures{app.user.id}
```

## Auditing what the starter emits

| Signal in starter | Why it is a problem |
| --- | --- |
| `add item` span per cart item | Sub-millisecond in-memory math. Emits 2–5 spans per order that tell you nothing beyond the item count. |
| `log.info("checkout started ... card ...")` | Duplicates the `checkout` span's start time and leaks a raw card number into logs. |
| `log.info("checkout finished in span ...")` | Duplicates the span's end time. Printing `span_id` manually does not correlate logs—the SDK handles trace context automatically. |
| `log.exception(...)` on decline | Already captured on the `checkout` span. Logging an expected business outcome (a declined card) at `ERROR` trains on-call to ignore real error alerts. |
| `checkout.failures{app.user.id}` | Duplicates `orders{outcome="declined"}`. Two counters for one fact eventually drift apart. |
| `orders{outcome, app.user.id}` | Right counter, wrong label: `app.user.id` creates a new time series for every customer forever. |
| `app.card.number` span attribute | Putting a Primary Account Number (PAN) in your trace backend pulls your observability stack into PCI-DSS scope. |
| `service.started{service.started_at}` | A counter incremented once per boot with a timestamp label—every restart mints a permanent dead time series. |

## What actually earns its keep

Start from the three questions on-call actually needs answered:

1. **How many checkouts succeeded vs. declined?** One `orders` counter labelled only by `outcome`.
2. **What happened to one specific order?** The root `checkout` span with `app.user.id`, `app.cart.items`, and—on decline—`StatusCode.ERROR` plus the recorded exception.
3. **Is the payment gateway slow?** The `charge` `CLIENT` span. That is a network hop to an external system, so it deserves its own span.

For in-memory loops, collapse the work into a single summary attribute on the parent span instead of emitting child spans—the same pattern you would use when validating line items on an invoice:

```python
# Parallel example: summarize in-memory loops on the parent span
subtotal = sum(line["amount"] for line in invoice["lines"])
span.set_attribute("app.invoice.line_count", len(invoice["lines"]))
```

> [!TIP]
> **Rule of thumb for child spans:** Create one when work can be slow or fail independently of its parent—almost always I/O (HTTP, RPC, DB query, disk). Tight in-memory loops belong as counts or totals on the parent span.

> [!WARNING]
> Never log expected user or business outcomes (invalid passwords, declined cards, 404s) at `ERROR`. Reserve `ERROR` logs for broken invariants or infrastructure failures that require operator action.

## Try it

Run the starter first and inspect the telemetry output: **67 spans, 16 metric series, and 25+ log records** for just 12 orders—plus raw card numbers in both spans and logs. Refactor the handler (leaving the traffic loop at the bottom untouched) until all checks pass.

**What to look for:** In the inspector, your final run should stay within **24 spans** (12 `checkout` + 12 `charge`), **3 metric series** (only `orders{outcome="ok"}` and `orders{outcome="declined"}`), and **at most 4 log records** (just the startup `INFO` line), with zero `ERROR` logs and zero card numbers anywhere.

