---
title: Metric views
summary: Reshape metrics in the SDK by dropping attributes and changing buckets, without touching the code that records them.
kind: code
minutes: 8
concepts: [View, MeterProvider, aggregation]
assumes: [Histograms, Cardinality]
sources:
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/__init__.py#MeterProvider"
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/aggregation.py#ExplicitBucketHistogramAggregation"
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/view.py#View"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/instrument.py#record"
  - "target/opentelemetry-python/exporter/opentelemetry-exporter-otlp-proto-http/src/opentelemetry/exporter/otlp/proto/http/metric_exporter/__init__.py#OTLPMetricExporter"
runtime: {service: api-gateway, auto_instrument: false}
checks:
- id: dropped
  type: metric
  title: '`http.server.requests` keeps only `http.route`'
  name: http.server.requests
  attributes: [http.route]
  attributes_absent: [user.id, http.user_agent]
- id: series
  type: metric
  title: That leaves at most 3 series
  name: http.server.requests
  series: {max: 3}
- id: buckets
  type: metric
  title: '`http.server.latency` has buckets that fit its latencies'
  name: http.server.latency
  spread: {max_share: 0.6, max_overflow: 0.05, min_used: 3}
hints:
  - "Define a list of two `View(...)` objects and pass `views=views` to `MeterProvider(...)` — leave the third-party library section untouched."
  - "`attribute_keys` is an allow-list: `View(instrument_name=\"http.server.requests\", attribute_keys={\"http.route\"})` drops `user.id` and `http.user_agent`."
  - "For `http.server.latency`, pass `aggregation=ExplicitBucketHistogramAggregation([0.05, 0.1, 0.25, 0.5, 1])` in a second `View`."
---

You know how to fix cardinality and histogram buckets in your own code — but what if the offending metric comes from a third-party library or auto-instrumentation you can't edit?

A **View** lets you intercept and reshape a metric stream inside the SDK, *before* it's aggregated or exported:

```text
Library code (cannot edit)                MeterProvider (Views)                      Exporter
rpc.client.calls                          View(attribute_keys={"rpc.method"})
 {rpc.method, request.id, client.ver} ──► drops request.id & client.ver        ──►   3 bounded series

rpc.client.duration                       View(aggregation=ExplicitBucket...)
 default ms buckets                   ──► replaces with [0.01 .. 1] s buckets  ──►   clean distribution
```

You configure views as a list on `MeterProvider` when setting up metrics:

```python
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View

views = [
    # Allow-list: keep only rpc.method, drop everything else
    View(instrument_name="rpc.client.calls", attribute_keys={"rpc.method"}),
    # Override the histogram's bucket boundaries
    View(
        instrument_name="rpc.client.duration",
        aggregation=ExplicitBucketHistogramAggregation([0.01, 0.05, 0.1, 0.25, 0.5, 1]),
    ),
]
provider = MeterProvider(metric_readers=[reader], resource=resource, views=views)
```

Views can also rename a metric (`name="new.name"`), drop noisy instruments completely (`aggregation=DropAggregation()`), or match groups of instruments with wildcards (`instrument_name="rpc.client.*"`).

> [!TIP]
> The Collector can drop attributes and filter metrics too (`transform` / `filter` processors), but fixing it in an SDK `View` is cheaper: the unwanted series are never allocated in your app's memory or serialized over the wire.

### Common traps

- **Treating `attribute_keys` as a deny-list.** `attribute_keys` is an **allow-list**: passing `{"rpc.method"}` keeps *only* `rpc.method` and drops every other attribute. Passing an empty set `set()` strips all attributes.
- **Forgetting to pass `views=views` to `MeterProvider`.** Creating `View` objects does nothing until they're registered on `MeterProvider(metric_readers=[reader], resource=..., views=views)`.
- **Editing the library code instead of adding a View.** In real services, upgrading the library would wipe out any local patch; Views survive upgrades cleanly.

## Try it

Run the starter **as-is** first and check the **Metrics** tab: the simulated third-party library blows up `http.server.requests` with `user.id` and `http.user_agent`, and `http.server.latency` uses default millisecond buckets.

Without modifying the library block:
1. Add a `View` for `http.server.requests` that allow-lists only `{"http.route"}`.
2. Add a `View` for `http.server.latency` with `ExplicitBucketHistogramAggregation` buckets suited to latencies around 20 ms–500 ms.
3. Pass `views=views` to `MeterProvider(...)`.

### What to look for

In the **Metrics** tab, `http.server.requests` should drop to **3 series** (one per `http.route`, with no `user.id` or `http.user_agent`), and `http.server.latency` should spread across your new buckets rather than piling into the first bucket.
