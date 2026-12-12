---
title: Counters
summary: Count things that happen, split by a few meaningful attributes.
kind: code
minutes: 6
concepts: [meter, counter, attributes, units]
assumes: [Basic Python]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/__init__.py#create_counter"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/__init__.py#get_meter"
runtime: {service: order-service}
checks:
- {id: counter, type: metric, title: '`orders.placed` is a counter with unit `{order}`', name: orders.placed, instrument: counter,
  unit: '{order}'}
- id: attrs
  type: metric
  title: It's split by `app.payment.method`
  name: orders.placed
  attributes: [app.payment.method]
  series: {max: 3}
  series_hint: 'One series per payment method: card, paypal, voucher. Per-order values belong on spans.'
- {id: total, type: metric, title: All 6 orders are counted, name: orders.placed, value: 6}
hints:
  - "Create the counter once with `meter.create_counter(...)` at the top, then call `.add(...)` inside the loop."
  - "Use `name=\"orders.placed\"`, `unit=\"{order}\"`, and an optional `description` when creating the counter."
  - "Inside the loop, record each order with `orders.add(1, {\"app.payment.method\": method})`."
---

Traces tell you what happened inside one request, but answering *"how many emails did we send per provider over the last 30 days?"* by scanning millions of spans is slow and expensive. **Metrics** solve the aggregate problem: instead of shipping every event, the SDK accumulates numbers in memory and exports a compact summary every few seconds.

A **Counter** is the workhorse metric instrument. It tracks values that only go up — requests served, bytes transferred, jobs completed. Every unique combination of attributes you pass to `.add()` becomes its own **time series**:

```text
emails.add(1, {"app.email.provider": "ses"})       ─┐
emails.add(1, {"app.email.provider": "ses"})       ─┴─► series 1: emails.sent{provider="ses"}      = 2
emails.add(1, {"app.email.provider": "postmark"})  ───► series 2: emails.sent{provider="postmark"} = 1
```

You obtain a `Meter` once (just like a `Tracer`), create the instrument once, and call `.add()` on every event:

```python
from opentelemetry import metrics

meter = metrics.get_meter("notifications")
emails = meter.create_counter(
    "emails.sent",
    unit="{email}",
    description="Transactional emails handed off to a provider",
)

for provider in ["ses", "ses", "postmark"]:
    emails.add(1, {"app.email.provider": provider})
```

### Naming and unit conventions

| Field | Convention | Good | Avoid |
|---|---|---|---|
| **Name** | Lowercase, dot-separated, no unit or `_total` suffix | `emails.sent` | `emails_sent_total`, `emails.count` |
| **Unit** | UCUM standard (`s`, `By`, `1`) or `{thing}` for countable items | `{email}`, `By` | `emails`, `count`, `MB` |
| **Attributes** | Small, bounded set of dimensions you group by | `app.email.provider` | `user.id`, `email.address` |

> [!NOTE]
> Prometheus-compatible backends (including VictoriaMetrics) automatically translate dots to underscores and append `_total` to monotonic counters. `orders.placed` with `app.payment.method="card"` shows up there as `orders_placed_total{app_payment_method="card"}`.

### Common traps

- **Creating the instrument inside a loop or request handler.** Define counters once at startup and reuse them; recreating instruments per request wastes memory and CPU.
- **Adding `_total` to the OpenTelemetry name.** Because exporters append `_total` for you, naming it `orders.placed.total` produces `orders_placed_total_total` in Prometheus.
- **Passing negative numbers.** Counters are strictly monotonic (non-negative). If a value can go both up and down (like active connections), use an `UpDownCounter` instead.

## Try it

1. Create a counter named `orders.placed` with unit `{order}` using `meter.create_counter(...)`.
2. Inside the loop, increment the counter by `1` for each order, tagged with `app.payment.method`.

### What to look for

Open the **Metrics** tab after running. You should see one metric card for `orders.placed` (`{order}`) containing **3 series** (`card`: 3, `paypal`: 2, `voucher`: 1), summing to 6 orders total.
