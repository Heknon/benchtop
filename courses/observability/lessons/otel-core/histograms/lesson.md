---
title: Histograms
summary: Record durations and sizes as distributions, and choose buckets that answer your questions.
kind: code
minutes: 8
concepts: [histogram, buckets, percentiles]
assumes: [Counters]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/__init__.py#create_histogram"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/instrument.py#record"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/metrics/_internal/__init__.py#get_meter"
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
runtime:
  service: order-service
checks:
  - id: hist
    type: metric
    title: "`order.processing.duration` is a histogram in seconds"
    name: order.processing.duration
    instrument: histogram
    unit: s
  - id: values
    type: metric
    title: The recorded values are seconds too
    name: order.processing.duration
    max: {lte: 5}
    max_hint: "With unit `s`, that's minutes per order. The unit is only a label: divide milliseconds by 1000 when you record."
  - id: buckets
    type: metric
    title: "The buckets fit this workload: the orders spread across them"
    name: order.processing.duration
    spread: {max_share: 0.5, max_overflow: 0.05, min_used: 4}
  - id: count
    type: metric
    title: All 200 orders are recorded
    name: order.processing.duration
    value: 200
hints:
  - "Two things must agree on seconds: the histogram's `unit` + bucket boundaries, and the values you pass to `.record(...)`."
  - "Pass `unit=\"s\"` and `explicit_bucket_boundaries_advisory=[0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1]` to `meter.create_histogram(...)`."
  - "`unit=\"s\"` is just metadata and converts nothing — record `elapsed_ms / 1000`."
---

Averages hide latency problems. If 99 requests finish in 20 ms and 1 request stalls for 10 seconds, the average is 120 ms — calm on a dashboard while real users are timing out. A **histogram** preserves the shape of the distribution by sorting measurements into **buckets** and exporting each bucket's count alongside the total `count` and `sum`.

```text
Recorded (s): 0.018, 0.042, 0.075, 0.090, 0.310
Boundary (≤):  0.025   0.05   0.10   0.25   0.50   +Inf
In bucket:       1      1      2      0      1      0
Cumulative:      1      2      4      4      5      5   (count=5, sum=0.535)
```

Backends estimate percentiles like p95 and p99 from those cumulative counts (for example with `histogram_quantile()`). Because a histogram discards the raw numbers, **your bucket boundaries determine what questions you can answer**:

```python
resize_duration = meter.create_histogram(
    "image.resize.duration",
    unit="s",
    description="Time to resize an uploaded image",
    explicit_bucket_boundaries_advisory=[0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5],
)
resize_duration.record(elapsed_ms / 1000)  # 45 ms → 0.045 s
```

### Choosing good buckets

1. **Span the real range.** Start slightly below your fastest observations and end above your slow tail. Everything past the last boundary lands in `+Inf`, where all resolution is lost.
2. **Place a boundary on every SLO threshold.** If your target is "99% under 500 ms", include `0.5` so you can compute the exact compliance ratio instead of interpolating.
3. **Stay dense where traffic clusters.** Percentiles are linearly interpolated *inside* a bucket. If 70% of requests fall in one wide bucket, p50 is a rough guess. Roughly doubling steps (`0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1`) give even resolution across orders of magnitude.
4. **Keep the list modest.** Every bucket is an extra time series per attribute combination; 8–15 boundaries is the sweet spot.

> [!TIP]
> OpenTelemetry semantic conventions standardize all durations in **seconds** (`s`), so `http.server.request.duration` and your custom timers share units, dashboards, and alerts. UIs format `0.045 s` as `45 ms` when displaying it.

### Common traps

- **Recording milliseconds under `unit="s"`.** The `unit` argument is purely metadata — the SDK never converts values. Passing `45` with `unit="s"` records a 45-second operation and shoves every sample into the `+Inf` overflow bucket.
- **Keeping default buckets for seconds.** The SDK's default boundaries (`0, 5, 10, 25, 50, …, 10000`) were sized for milliseconds. Record seconds with default buckets and almost every sample piles into the single `<= 5` bucket.

## Try it

Run the starter first to see what the histogram looks like with milliseconds and default buckets. Then:

1. Change `order.processing.duration` to `unit="s"` and supply `explicit_bucket_boundaries_advisory` suited to a 10–600 ms workload (mostly 20–100 ms).
2. Convert `elapsed_ms` to seconds when calling `duration.record(...)`.

### What to look for

Compare the bucket chart in the **Metrics** tab before and after. Once fixed, the 200 orders should spread cleanly across at least 4 buckets, peaking between `0.025` and `0.1`, with almost nothing spilling into overflow.
