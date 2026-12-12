---
title: Your first experiment
summary: Test whether checkout stays fast when its inventory dependency slows down.
kind: experiment
minutes: 8
concepts: [hypothesis, steady state, latency injection]
assumes: [What chaos engineering is, Latency percentiles]
sources:
  - "scenarios/shop/app.py#apply_chaos"
  - "scenarios/shop/app.py#set_chaos"
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools: ["victoriametrics:explore"]
experiment:
  hypothesis: Checkout p95 latency stays under 1 s when inventory adds 300 ms to every request.
  steady_state:
    backend: victoriametrics
    query: histogram_quantile(0.95, sum by (le) (rate(http_server_request_duration_seconds_bucket{service_name="checkout"}[30s])))
    label: checkout p95 (s)
    threshold: 1.0
    abort_at: 3.0
  baseline_s: 40
  inject: {inventory: {latency_ms: 300}}
  duration_s: 60
  recovery_s: 40
quiz:
  questions:
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: "Yes, p95 stayed under the limit"}
        - {id: rejected, label: "No, p95 crossed the limit"}
        - {id: aborted, label: "The experiment was aborted"}
      explanation: "The live steady-state chart is the verdict. A chaos experiment only works when you define a measurable pass/fail boundary beforehand instead of squinting at dashboards afterward."
    - id: why-more
      prompt: Checkout's p95 rose by *more* than 300 ms. Why?
      options:
        - {id: jitter, label: "The injected delay varies per request, and p95 picks the slow end of that range"}
        - {id: twice, label: "Checkout calls inventory twice per order"}
        - {id: cpu, label: "The fault also made checkout's CPU busy"}
      answer: jitter
      explanation: "The fault injects 300 ms ± 30% jitter, and p95 sits on the slow tail of that spread—which is exactly why SLOs and chaos hypotheses use percentiles instead of averages. Histogram bucketing amplifies the jump too: `histogram_quantile` linearly interpolates across wide buckets (0.25 s, 0.5 s, 0.75 s), so the reported p95 can shift further than the raw delay."
    - id: radius
      prompt: Which service got slower without being touched? Check in Grafana.
      options:
        - {id: storefront, label: "`storefront`"}
        - {id: payments, label: "`payments`"}
        - {id: loadgen, label: "None"}
      answer: storefront
      explanation: "Storefront calls both checkout and inventory synchronously, so it inherits the delay without being directly faulted. Latency always walks up the call graph—that upstream footprint is your blast radius."
---

Chaos engineering is not "break things in production and see what happens." It is a controlled experiment built around a **steady-state hypothesis**: a measurable signal of normal customer experience that you commit to *before* injecting any fault.

If you skip the hypothesis, every experiment ends in hand-waving ("looks fine to me"). Writing down a concrete SLI and threshold turns a gut check into a falsifiable test.

**Hypothesis:** `checkout` p95 latency stays under **1.0 s** even when its `inventory` dependency adds **300 ms** to every request.

## The steady-state metric

The experiment evaluates this query every few seconds on the live chart:

```promql
histogram_quantile(0.95,
  sum by (le) (rate(http_server_request_duration_seconds_bucket{service_name="checkout"}[30s])))
```

Notice two deliberate choices here:

- **Percentile, not average:** averages smooth over jitter and slow outliers. Customers feel the tail, so steady-state latency hypotheses use p95 or p99.
- **Short rate window (`[30s]`):** a 30-second window makes the chart react within seconds of fault injection, at the cost of a slightly noisier line. In production experiments you typically run longer windows over longer durations to filter out traffic noise.

## What to watch on the live chart

When you press **Start experiment**, watch the three phases unfold:

1. **Baseline (40 s):** establishes `checkout`'s normal p95 band before anything changes. Note where the line naturally sits and how much it jitters.
2. **Fault injection (60 s):** adds ~300 ms of latency to `inventory`. Watch how quickly `checkout` p95 climbs, whether it crosses the dashed **1.0 s hypothesis limit**, and by *how much* it rises compared to the 300 ms you injected.
3. **Recovery (40 s):** removes the fault. A healthy system snaps back to its baseline band—if latency stayed elevated, you would have uncovered lingering queues or stuck state.

The solid red line at **3.0 s** is the **abort condition**: if p95 ever crosses it, the lab pulls the fault immediately without waiting for the 60 seconds to finish.

> [!TIP]
> Do not stare only at `checkout`. While the fault is active, open **Grafana Explore** and check latency across *all* services (`storefront`, `checkout`, `inventory`, `payments`). One untouched service slows down too—spot which one before answering the quiz.

Once the recovery phase finishes, answer the questions below using the chart and what you saw in Grafana.

