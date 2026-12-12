---
title: Cardinality
summary: Why one innocent attribute can create thousands of time series, and how to fix it.
kind: code
minutes: 7
concepts: [cardinality, time series, attributes]
assumes: [Counters]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/__init__.py#get_meter"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/__init__.py#create_counter"
runtime: {service: api-gateway}
checks:
- id: no-user
  type: metric
  title: '`api.requests` no longer has a `user.id` attribute'
  name: api.requests
  attributes_absent: [user.id]
  absent_hint: User ids belong on spans and logs, not on metrics.
- id: tier
  type: metric
  title: It's split by `app.user.tier` instead
  name: api.requests
  attributes: [app.user.tier, http.route]
- id: series
  type: metric
  title: At most 6 time series
  name: api.requests
  series: {max: 6}
  series_hint: Every unique combination of attribute values is a separate series.
hints:
  - "Look at the attribute dict passed to `requests_total.add(...)`: `user` has 500 unique values, whereas `tier` only has 3."
  - "Drop `\"user.id\"` from the metric attributes and record `\"app.user.tier\"` alongside `\"http.route\"`."
  - "Change the call to `requests_total.add(1, {\"http.route\": route, \"app.user.tier\": tier})`."
---

Adding one innocent-looking attribute — `customer_id`, `order_id`, or a raw URL path — is the fastest way to blow up a metrics bill or OOM a Prometheus server.

Every unique combination of attribute values on a metric creates a separate **time series** that your backend must index in memory and store on disk. The total number of combinations is the metric's **cardinality**, and attributes *multiply*:

```text
webhooks.delivered{http.response.status_code, customer.id}
  4 statuses × 2,000 customers = 8,000 series   ← unbounded; grows with every signup

webhooks.delivered{http.response.status_code, app.plan.type}
  4 statuses × 3 plans         =    12 series   ← bounded; stays flat at 10M users
```

The fix is to bucket or replace unbounded identifiers with a small, finite dimension:

```python
# Avoid: one series per customer, growing without limit
webhooks.add(1, {"http.response.status_code": status, "customer.id": customer_id})

# Prefer: bounded dimension with 3 known values
webhooks.add(1, {"http.response.status_code": status, "app.plan.type": plan_type})
```

### Where each attribute belongs

| Attribute type | Examples | Metrics | Spans & Logs |
|---|---|---|---|
| **Bounded** (small, known set) | `http.route`, `app.plan.type`, `region`, status code | Yes | Yes |
| **Unbounded** (grows with traffic/users) | `user.id`, `order.id`, `request.id`, raw URLs, timestamps | **No** | Yes |

> [!TIP]
> High-cardinality IDs are completely fine on **spans and logs**, where every record is already stored individually. When you need to jump from a metric spike to a specific user's request, link them with **exemplars** (covered next).

### Common traps

- **Recording raw URLs instead of route templates.** `/users/4821/orders` has unbounded cardinality; `/users/{id}/orders` has cardinality 1.
- **Stacking attributes on histograms.** A histogram's bucket count multiplies the series count too: `5 routes × 4 regions × 3 tiers × 10 buckets = 600 series` from a single metric.
- **Overlooking resource attributes.** `service.instance.id` or Kubernetes pod names attach to *every* metric emitted by the process, creating fresh series on every deploy. That's usually fine, but don't add per-request values to a `Resource`.

## Try it

1. Run the starter **as-is** first and open the **Metrics** tab — observe the hundreds of time series generated for `api.requests` and the cardinality warning.
2. Replace `user.id` with `app.user.tier` (keeping `http.route`) and run again.

### What to look for

In the **Metrics** tab, `api.requests` should drop from hundreds of series down to **6 series** (2 routes × 3 tiers) while still summing to all 2,000 requests, with no `user.id` attribute present.
