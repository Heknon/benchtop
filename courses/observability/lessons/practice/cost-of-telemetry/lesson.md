---
title: The cost of telemetry
summary: Estimate series, span and log volume with back-of-envelope arithmetic, and choose between sampling, dropping and aggregating.
kind: quiz
minutes: 10
concepts: [cardinality, series count, span volume, log volume, head sampling, tail sampling, aggregation]
assumes: [Metrics, Spans, Structured logs]
sources:
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/trace/sampling.py#TraceIdRatioBased"
  - "target/opentelemetry-collector-contrib/processor/tailsamplingprocessor/config.go#Config"
  - "target/opentelemetry-collector-contrib/processor/filterprocessor/config.go#Config"
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/view.py#View"
  - "scenarios/shop/app.py#start_checkout"
quiz:
  questions:
    - id: series
      prompt: "`http.server.request.duration` has 20 routes, 3 methods and 6 status codes. It runs on 12 pods, and each pod's `service.instance.id` becomes a label. Stored Prometheus-style, each combination is 15 buckets plus `_sum` and `_count`. What is the worst-case series count?"
      options:
        - {id: a, label: "360"}
        - {id: b, label: "4,320"}
        - {id: c, label: "73,440"}
        - {id: d, label: "1,468,800"}
      answer: c
      explanation: "20 × 3 × 6 = 360 label combinations, × 12 pods = 4,320 histograms, × 17 series per histogram (15 buckets + `_sum` + `_count`) = 73,440 series. Real counts are somewhat lower because not every route returns every status code, but you must size for the worst case. Forgetting the bucket multiplier (4,320) or pods (360) underestimates cost by an order of magnitude."
      hint: Multiply every label dimension (including pods), then multiply by the total series one Prometheus-style histogram creates (`buckets + 2`).
    - id: user-id
      prompt: "Someone adds `app.user.id` (50,000 active users) to a counter that had 360 attribute combinations, on one pod. What's the upper bound on its series count now?"
      options:
        - {id: a, label: "50,360"}
        - {id: b, label: "360,000"}
        - {id: c, label: "18,000,000"}
      answer: c
      explanation: "Metric dimensions multiply, they don't add: 360 × 50,000 = 18,000,000 potential series (50,360 is the classic addition trap). Even if each user only hits 2% of routes, that is still 360,000 series for a single counter—and it grows forever with user signups. Keep user IDs on spans."
      hint: Adding a new label does not add its cardinality to existing series—it multiplies them.
    - id: spans
      prompt: "A service handles 200 requests per second. Each request produces 25 spans, about 1 KB each. Roughly how much span data per day, before sampling?"
      options:
        - {id: a, label: "4.3 GB"}
        - {id: b, label: "43 GB"}
        - {id: c, label: "432 GB"}
        - {id: d, label: "4.3 TB"}
      answer: c
      explanation: "200 req/s × 25 spans = 5,000 spans/s. Multiply by 86,400 seconds/day = 432,000,000 spans/day. At 1 KB each, that is ~432 GB/day (43 GB is off by a factor of 10). Notice that cutting spans per request in half saves just as much as cutting traffic in half."
      hint: "Compute spans/second first, multiply by 86,400 seconds/day, then multiply by 1 KB."
    - id: logs
      prompt: "The same service writes one 400-byte INFO log per request (\"request handled\"). How much is that over a 30-day retention?"
      options:
        - {id: a, label: "About 2 GB"}
        - {id: b, label: "About 21 GB"}
        - {id: c, label: "About 207 GB"}
        - {id: d, label: "About 2 TB"}
      answer: c
      explanation: "200 req/s × 400 B = 80 KB/s. Multiply by 86,400 s/day ≈ 6.91 GB/day, × 30 days ≈ 207 GB—all to record a fact already captured by HTTP server metrics and spans. Per-request `INFO` logs are usually the fastest, safest line item to cut."
      hint: "Find bytes/second, multiply by 86,400 for one day, then multiply by 30 days."
    - id: sampling-metrics
      prompt: "You turn on 10% head sampling for traces. Which of these still gives you an unsampled request rate?"
      options:
        - {id: spans, label: "Counting server spans in the trace backend"}
        - {id: spans10, label: "Counting server spans and multiplying by 10"}
        - {id: metric, label: "`rate(http_server_request_duration_seconds_count[5m])`"}
      answer: metric
      explanation: "Metrics are aggregated in-process for every request and never pass through the trace sampler, so the histogram's `_count` stays exact. Multiplying 10%-sampled spans by 10 is only a rough estimate and gets wildly noisy for low-traffic routes or rare 5xx errors."
      hint: Which signal observes 100% of requests in-process regardless of the trace sampler?
    - id: cardinality-sampling
      prompt: "Your trace sampler keeps 1% of traces. Does that reduce the number of series of a metric recorded in the same service?"
      options:
        - {id: reduces, label: "Yes, by about 99%"}
        - {id: partly, label: "Somewhat, because rare combinations stop appearing"}
        - {id: unaffected, label: "No, the sampler only affects spans"}
      answer: unaffected
      explanation: "Trace samplers only govern span export; metric pipelines are completely separate. Metric series count is determined solely by unique label combinations. To reduce metric cardinality, drop or bound labels in code, via an SDK View, or in the Collector."
      hint: Ask whether metrics and traces share the same sampling pipeline in OpenTelemetry.
    - id: tail
      prompt: "You must keep every trace that has an error or takes over 1 s, but only 1% of the rest. Which technique?"
      options:
        - {id: head, label: "Head sampling at 1% in the SDK"}
        - {id: tail, label: "Tail sampling in the Collector"}
        - {id: drop, label: "Drop all successful spans in the Collector"}
        - {id: aggregate, label: "Replace traces with a latency histogram"}
      answer: tail
      explanation: "Head sampling decides at the root span's start—before you know whether the request will error or run slow—so 1% head sampling drops 99% of your failures too. Tail sampling buffers complete traces in the Collector and applies policies (error, latency > 1 s, 1% baseline) after the trace finishes. The tradeoff: higher Collector RAM and trace-ID-aware load balancing so all spans of a trace land on the same Collector."
      hint: You only know if a request failed or exceeded 1 s *after* it finishes. Which sampling point waits until the end?
    - id: chatty
      prompt: "A third-party library emits 5,000 DEBUG log lines per second. Nobody has ever queried them."
      options:
        - {id: sample, label: "Sample them at 10%"}
        - {id: drop, label: "Drop them: raise that logger's level, or filter in the Collector"}
        - {id: aggregate, label: "Turn them into a metric"}
      answer: drop
      explanation: "Never sample noise—10% of 5,000 useless lines/second is still 43 million useless lines per day. Raise that library's log level (`logging.getLogger(\"that.library\").setLevel(logging.WARNING)`) or drop `DEBUG` records in the Collector."
      hint: If nobody ever queries a signal, is paying for 10% of it still a waste?
    - id: raw-path
      prompt: "A custom middleware sets `http.route` to the raw path (`/users/8812/orders`), so the metric has 20,000 route values. What's the fix?"
      options:
        - {id: sample, label: "Sample the metric"}
        - {id: drop, label: "Drop `http.route` from the metric"}
        - {id: template, label: "Record the route template, `/users/{id}/orders`"}
      answer: template
      explanation: "Normalize to the route template (`/users/{id}/orders`) at the source. That collapses 20,000 unbounded values into a handful of routes while preserving per-endpoint dashboards and alerts. Dropping `http.route` blinds per-route debugging, and you cannot sample away metric cardinality. Keep the raw path on `url.path` in spans if needed."
      hint: How do you keep the per-endpoint breakdown while bounding the label's distinct values?
hints:
  - "Metric series multiply across every label dimension—and Prometheus-style histograms multiply again by `(buckets + 2)`."
  - "Volume math uses `86,400` seconds per day: `events/s × bytes × 86,400 × retention_days`."
  - "Remember the three levers: **drop** unused noise, **aggregate** high-cardinality values into bounded groups, and **sample** high-volume traces (head vs. tail)."
---

Observability bills rarely explode because of one catastrophic bug—they creep up because teams never do the arithmetic before shipping. One extra label on a histogram, one chatty `INFO` log per request, or five unnecessary child spans per RPC looks tiny on a laptop. Multiplied by production traffic and 86,400 seconds a day, it quietly becomes a six-figure line item.

The good news: telemetry cost is just back-of-envelope multiplication. You can estimate the impact of any instrumentation change in 30 seconds before opening a PR.

## Three formulas that explain 90% of your bill

```text
METRICS (cardinality = active time series)
  series           = values(label_1) × values(label_2) × … × pods
  histogram series = series × (buckets + 2)              # + _sum and _count

SPANS (volume = ingestion + storage)
  spans / day      = requests/s × spans_per_request × 86,400
  bytes / day      = spans/day × ~1 KB

LOGS (volume = ingestion × retention)
  bytes / day      = lines/s × bytes_per_line × 86,400
  stored bytes     = bytes/day × retention_days
```

### A worked example

Suppose a payments service runs on **5 pods** at **50 req/s**:

- **Histogram:** 10 routes × 4 status codes × 5 pods = 200 combinations. With 12 buckets (`12 + 2 = 14` series each), that is **2,800 active series**. Add a `tenant_id` label with 1,000 tenants and it jumps to **2,800,000 series** overnight.
- **Spans:** 50 req/s × 10 spans × 86,400 s = **43.2M spans/day** (~43 GB/day unsampled).
- **Logs:** 1 extra 500 B `INFO` log per request = 25 KB/s × 86,400 = **2.16 GB/day**, or **65 GB** over 30 days—for one log line.

## Three levers to cut cost without going blind

| Lever | What it does | Reach for it when |
| --- | --- | --- |
| **Drop** | Never emit, or filter out in the Collector | Nobody reads it (`/healthz` spans, chatty `DEBUG` logs, duplicate counters) |
| **Aggregate** | Replace unbounded values with bounded buckets/templates, or replace per-event logs with metrics | Raw URLs (`/users/42`) → route templates (`/users/{id}`); per-request counts → counters |
| **Sample** | Keep a subset of traces (head or tail) | High-volume traces where representative examples + 100% of errors are enough |

> [!WARNING]
> **Two traps that burn teams:**
> 1. **Forgetting the histogram multiplier.** Every label you add to a histogram costs `buckets + 2` times as much as adding it to a counter.
> 2. **Thinking trace sampling lowers metric cardinality.** Trace samplers only filter spans; metrics are aggregated in-process for 100% of traffic.

> [!NOTE]
> Vendor pricing models vary (per-series, per-GB ingested, per-span), but the underlying physics—series count, spans/day, and bytes/day—never changes. Estimate the units first, then apply your vendor's rate card.

## Try it

Work through the 9 questions below. Keep a mental scratchpad handy—every calculation uses the three formulas above (`86,400` seconds/day).

**What to look for:** Notice how metric dimensions *multiply* rather than add, why head sampling and tail sampling behave completely differently on rare errors, and when dropping or templating beats sampling every time.

