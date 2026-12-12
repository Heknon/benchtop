---
title: Review an under-instrumented handler
summary: Add the least telemetry that answers three concrete questions about a shipping handler that fails silently.
kind: code
minutes: 12
concepts: [telemetry review, swallowed exceptions, client spans, span status, low-cardinality metrics, telemetry budget]
assumes: [Spans, Metrics, Span status and exceptions]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#SpanKind"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/status.py#Status"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/status.py#StatusCode"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/__init__.py#create_counter"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#record_exception"
runtime: {service: shipping-service}
checks:
- id: failed-status
  type: span
  title: 'Q1: the two orders that didn''t ship have an error `ship order` span'
  where: {name: ship order, status: error}
  count: 2
- id: exception
  type: span
  title: 'Q1: the exception (why it failed) is recorded'
  where: {status: error, exception: true}
  count: {min: 2}
- id: shipped-ok
  type: span
  title: The eight orders that shipped are not marked as errors
  where: {name: ship order, status: unset}
  count: 8
- id: dependency-spans
  type: span
  title: 'Q2: each dependency call is a child client span with `server.address`'
  where:
    kind: client
    parent: ship order
    attributes: {server.address: '*'}
  count: {min: 30}
  distinct:
    server.address: {min: 3}
  distinct_hint: Name each dependency by its own host, so traces can be grouped by what was called.
- id: slow-visible
  type: span
  title: 'Q2: the slow carrier call shows up as its own span'
  where: {kind: client, min_duration_ms: 150}
  count: {min: 1}
- id: shipments
  type: metric
  title: 'Q3: a `shipments` counter by `app.carrier` and `outcome`'
  name: shipments
  instrument: counter
  attributes: [app.carrier, outcome]
  attributes_absent: [app.order.id]
  absent_hint: Order ids belong on the span. On a metric, each order becomes its own series.
  attribute_values:
    outcome: [shipped, failed]
  attribute_values_hint: Count failures as failed, or 'how many fail per carrier' reads 0.
- id: budget
  type: budget
  title: 'Within budget: 40 spans, 6 series, 2 log records'
  spans: {max: 40}
  series: {max: 6}
  logs: {max: 2}
  hint: Three questions, three answers. Is anything here answering a fourth one nobody asked?
hints:
  - "For Q1 (swallowed failures): capture the exception (`except Exception as e:`), attach it to the `ship order` span with `span.record_exception(e)`, and set the span status to `Status(StatusCode.ERROR, str(e))` before returning `queued`."
  - "For Q2 (slow dependency): wrap each of the three dependency calls inside `ship_order` with a `SpanKind.CLIENT` child span and set `server.address` to that dependency's distinct host (`address-service`, `api.{carrier}.example`, `label-printer`)."
  - "For Q3 (failure counts per carrier): create a `shipments` counter (`meter.create_counter(\"shipments\", unit=\"{shipment}\")`) and increment it with `{\"app.carrier\": carrier, \"outcome\": \"shipped\"}` on success and `\"failed\"` in the `except` block—never include `app.order.id`."
---

A crashing service is loud; a silently failing service is dangerous. In the starter code, a shipping handler catches exceptions from downstream calls and returns `{"status": "queued"}` because a nightly job retries them later. The root span ends with status *unset*, there are no child spans around the three external calls, and there are no metrics. To on-call, the service looks 100% healthy while shipments quietly pile up and one carrier slows to a crawl.

Instead of instrumenting everything blindly, start from the three concrete questions on-call needs answered:

1. **Why didn't order `o-1003` ship?**
2. **Shipping got slower last week—which dependency is causing it?**
3. **How many shipments fail, broken down by carrier?**

## Mapping questions to the minimum right signals

| Question | Scope | Right signal |
| --- | --- | --- |
| Q1: Why did `o-1003` fail? | Single order | `ship order` span: `record_exception(e)` + `StatusCode.ERROR` |
| Q2: Which dependency is slow? | Breakdown inside a request | `CLIENT` child span per external call with `server.address` |
| Q3: Failure count per carrier? | Aggregate over all orders | `shipments` counter labelled by `app.carrier` and `outcome` |

Here is what the trace waterfall looks like before and after adding `CLIENT` spans around the I/O boundaries:

```text
BEFORE (opaque 230ms block)
ship order ████████████████████████████████████████████ 230ms  (status: UNSET)

AFTER (the slow dependency jumps out immediately)
ship order ████████████████████████████████████████████ 230ms
  ├─ validate address (address-service)        █ 5ms
  ├─ carrier quote    (api.swiftship.example)  ████████████████████████████ 215ms
  └─ print label      (label-printer)          ██ 8ms
```

## Three patterns—and the traps to avoid

### 1. Handled exceptions are still operational failures
Catching an exception to keep a user-facing fallback working is a product choice, not a successful shipment. Record the exception on the active span and mark its status as `ERROR`, then return your fallback as before. Here is the same pattern in a webhook dispatcher:

```python
# Parallel example: fallback return without hiding the failure from traces
except WebhookTimeout as err:
    span.record_exception(err)
    span.set_status(Status(StatusCode.ERROR, str(err)))
    deliveries.add(1, {"app.provider": provider, "outcome": "failed"})
    return {"status": "retry_scheduled"}
```

> [!WARNING]
> Calling `span.record_exception(e)` alone attaches an exception event, **not** an error status. Trace search for `status=ERROR` will still miss the span unless you also call `span.set_status(Status(StatusCode.ERROR, str(e)))`.

### 2. Put `CLIENT` spans on network boundaries, not arithmetic
The handler calls three external systems. Wrap each call inside `ship_order` in a child span with `kind=SpanKind.CLIENT` and a distinct `server.address` so traces can be grouped by upstream host:

- `validate_address` → `address-service`
- `carrier_quote` → `api.parcelpost.example` or `api.swiftship.example`
- `print_label` → `label-printer`

### 3. Keep metric labels low-cardinality
Aggregating traces to count failures breaks once trace sampling is turned on and scales poorly at high volume. A `shipments` counter with `app.carrier` (2 values) and `outcome` (`shipped` / `failed`) produces at most 4 time series forever. Keep `app.order.id` on the span, never on the metric.

> [!NOTE]
> Notice the telemetry budget allows up to 40 spans, 6 series, and 2 logs. Resist adding redundant logs for failures already recorded on the span—answering the same question twice is how handlers become over-instrumented.

## Try it

Run the starter first: you will see 10 green `ship order` spans even though `o-1003` and `o-1008` failed to print labels. Instrument `ship_order` (leaving the simulated dependencies and traffic loop untouched) until every check passes.

**What to look for:** In the inspector, `o-1003` and `o-1008` should show red `ERROR` spans carrying `LabelPrinterError`, the other 8 orders should stay `UNSET`, `api.swiftship.example` client spans should stand out at >150 ms in the waterfall, and `shipments` should show counts split cleanly by `app.carrier` and `outcome`.

