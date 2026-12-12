---
title: Design telemetry from questions
summary: Instrument a checkout feature from scratch so that four operational questions each have an answer in the right signal.
kind: code
minutes: 15
concepts: [instrumentation design, signal choice, cardinality, sampling, log correlation, telemetry budget]
assumes: [Spans, Metrics, Histograms, Structured logs, Log correlation]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/status.py#Status"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/status.py#StatusCode"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/instrument.py#record"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#record_exception"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#set_status"
runtime: {service: checkout-service}
checks:
- id: q1-q2-metric
  type: metric
  title: 'Q1, Q2: an `orders` counter by `outcome` and `app.payment.provider`'
  name: orders
  instrument: counter
  attributes: [outcome, app.payment.provider]
  attributes_absent: [app.order.id, app.user.id]
  absent_hint: Ids give each order or user its own time series. They belong on the span.
  attribute_values:
    outcome: [ok, failed]
  attribute_values_hint: Count failed checkouts too, or 'what share fail' can't be answered.
- id: q3-metric
  type: metric
  title: 'Q3: a `checkout.duration` histogram in seconds, by `app.user.tier`'
  name: checkout.duration
  instrument: histogram
  unit: s
  attributes: [app.user.tier]
  attributes_absent: [app.order.id, app.user.id]
  max: {lte: 5}
  max_hint: 'With unit `s`, record seconds: `time.perf_counter()` differences already are.'
  mean_gap: {attribute: app.user.tier, high: gold, min: 0.03}
  mean_gap_hint: 'Time the whole checkout, from start to finish: gold orders also wait for the loyalty discount, and Q3 is
    about what the customer waits for.'
- id: q4-span
  type: span
  title: 'Q4: one root `checkout` span per order with `app.order.id`, `app.user.tier` and `app.payment.provider`'
  where:
    name: checkout
    parent: root
    attributes: {app.order.id: '*', app.user.tier: '*', app.payment.provider: '*'}
  count: 20
- id: q4-failure
  type: span
  title: 'Q4: failed orders have an error `checkout` span with the exception'
  where: {name: checkout, status: error, exception: true}
  count: 3
- id: q4-log
  type: log
  title: 'Q4: each failure writes one correlated log record with `app.order.id`'
  attributes: {app.order.id: '~^o-2\d{3}$'}
  correlated: true
  count: 3
- id: structured
  type: log
  title: Order ids are attributes, not baked into messages
  body: ~o-\d+
  count: {max: 0}
- id: budget
  type: budget
  title: 'Within budget: 40 spans, 12 series, 4 log records'
  spans: {max: 40}
  series: {max: 12}
  logs: {max: 4}
  hint: Count the series each metric's attributes multiply out to, and check that no log line repeats what a span says.
hints:
  - "Start with the trace (Q4): wrap `place_order` in a root `checkout` span and attach `app.order.id`, `app.user.tier`, and `app.payment.provider` as span attributes."
  - "Next, add the two metrics: one `orders` counter (Q1 + Q2) with `outcome` (`\"ok\"` / `\"failed\"`) and `app.payment.provider`, and one `checkout.duration` histogram (Q3, `unit=\"s\"`) timed with `time.perf_counter()` across the *entire* `place_order` call and labelled by `app.user.tier`."
  - "Finally, handle failures inside the `except PaymentFailed as e:` block: call `span.record_exception(e)` and `span.set_status(Status(StatusCode.ERROR, str(e)))`, and emit one structured `log.warning(\"payment failed\", extra={\"app.order.id\": order[\"id\"], ...})` inside the span—without putting the order ID into the message text."
---

The worst way to instrument a new feature is to start from the SDK docs ("let's add a few counters, a couple of spans, and log every step"). That guarantees you will pay for noise while still missing the one answer on-call needs at 2 a.m.

Good instrumentation starts from the **questions** the team will ask in production. Before this checkout feature ships, operations and support have agreed on four:

1. **How many orders per minute, and what share fail?**
2. **Which payment provider fails most?**
3. **Is checkout slower for gold users?**
4. **What happened to order `o-2009`?** (Support has the order ID and nothing else.)

Your job is to instrument `place_order` from scratch using the exact names the checks expect: an `orders` counter, a `checkout.duration` histogram (in seconds), a root `checkout` span, and a structured failure log.

## Designing from questions to signals

```text
Q1: Orders/min + fail share? ──┐
Q2: Worst payment provider?  ──┴─> Counter: orders{outcome, app.payment.provider}   (2 × 3 = 6 series)
Q3: Slower for gold users?   ────> Histogram: checkout.duration{app.user.tier}      (2 series)
Q4: What happened to o-2009? ──┬─> Span: checkout (order.id, user.tier, provider, error + exception)
                               └─> Failure log: correlated WARNING with app.order.id in extra={}
```

Notice how cleanly the cardinality stays bounded:

| Attribute | Distinct values | Metric label? | Span / Log attribute? |
| --- | --- | --- | --- |
| `outcome` | 2 (`ok`, `failed`) | Yes | Optional |
| `app.payment.provider` | 3 | Yes | Yes |
| `app.user.tier` | 2 (`standard`, `gold`) | Yes | Yes |
| `app.order.id`, `app.user.id` | Unbounded | **Never** | Yes |

Combining Q1 and Q2 into a single `orders` counter keeps total metric series at 8 (6 for `orders` + 2 for `checkout.duration`), comfortably inside the 12-series budget.

## Why failures need a correlated log too

In production, traces are usually sampled. At 10% head sampling, 9 out of 10 traces are dropped—including `o-2009`. Writing a single structured `WARNING` log **only on failure**, emitted inside the active `checkout` span, guarantees that support can always find what failed while still linking to the trace whenever it was sampled in.

Put the identifier in structured attributes (`extra={...}`), never interpolated into the message string. Here is the same pattern in an invoice worker:

```python
# Parallel example: structured failure log inside an active span
except GatewayError as err:
    span.record_exception(err)
    span.set_status(Status(StatusCode.ERROR, str(err)))
    log.warning(
        "invoice charge failed",
        extra={"app.invoice.id": invoice["id"], "app.gateway": gateway},
    )
```

> [!WARNING]
> **Two classic traps in this exercise:**
> - **Timing only `pay()` instead of the whole checkout.** Gold users also call `loyalty_discount()`, which adds 60–90 ms. Start `time.perf_counter()` at the top of `place_order` and record the elapsed seconds at the end so Q3 reflects what the customer actually waits for.
> - **Wrong units.** `time.perf_counter()` already returns seconds (`unit="s"`). Multiplying by 1000 will report 80-second checkouts and fail the duration check.

> [!TIP]
> Do not log successful orders. Every order already has a span and a counter increment; logging successes as well would blow past the 4-log budget and repeat the over-instrumentation anti-pattern.

## Try it

Instrument `place_order` in the starter file. Leave the simulated dependencies (`loyalty_discount`, `pay`) and the traffic loop at the bottom unchanged—the checks expect 20 orders, 3 of which fail.

**What to look for:** In the inspector, verify you have **20 root `checkout` spans** (3 marked `ERROR` with recorded exceptions), **3 correlated failure logs** with `app.order.id` as an attribute (and not inside the log message text), an `orders` counter split by `outcome` and `app.payment.provider`, and `checkout.duration` showing noticeably higher latency for `gold` than `standard`.

