---
title: When retries make it worse
summary: Retries hide errors from users, but multiply load on a dependency that's already struggling.
kind: experiment
minutes: 9
concepts: [retries, load amplification, retry storm]
assumes: [Blast radius]
sources:
  - "scenarios/shop/app.py#apply_chaos"
  - "scenarios/shop/app.py#checkout"
  - "scenarios/shop/app.py#set_chaos"
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools: ["victoriametrics:explore"]
experiment:
  hypothesis: With 3 retries, payments receives at most 1.5× as many requests as checkout makes orders, even when 40% of payment calls fail.
  steady_state:
    backend: victoriametrics
    query: sum(rate(http_server_request_duration_seconds_count{service_name="payments",http_route="/charge"}[30s])) / sum(rate(http_server_request_duration_seconds_count{service_name="checkout",http_route="/checkout"}[30s]))
    label: payments calls per checkout
    threshold: 1.5
    abort_at: 4
  baseline_s: 40
  inject: {payments: {error_rate: 0.4}, checkout: {retries: 3}}
  duration_s: 60
  recovery_s: 40
quiz:
  questions:
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: "Yes"}
        - {id: rejected, label: "No"}
        - {id: aborted, label: "Aborted"}
      explanation: "Each failed attempt spawns another call. With failure rate r = 0.40 and up to 3 retries, the expected calls per checkout are 1 + 0.4 + 0.16 + 0.064 ≈ 1.62—crossing the 1.5× hypothesis limit."
    - id: success
      prompt: What happened to the storefront checkout success rate compared with the previous experiment?
      options:
        - {id: better, label: "Much better: most failures were hidden by retries"}
        - {id: worse, label: "Worse"}
        - {id: same, label: "About the same"}
      answer: better
      explanation: "Four total attempts drop a 40% per-call failure rate down to 0.4⁴ ≈ 2.5% visible failure. That illusion of health is what makes naive retries so seductive—and so dangerous."
    - id: risk
      prompt: Payments slows down as its concurrent requests grow. What's the danger of these retries during a real outage?
      options:
        - {id: storm, label: "A retry storm: extra load makes payments slower and less reliable, which triggers more retries"}
        - {id: none, label: "None: retries only happen when calls fail"}
        - {id: cost, label: "Only a slightly bigger cloud bill"}
      answer: storm
      explanation: "Retries pour extra traffic onto a dependency at the exact moment it is least able to handle it, creating a self-sustaining positive feedback loop. Always pair retries with exponential backoff + jitter, a retry budget (e.g., cap retries at 10% of normal traffic), and circuit breakers."
---

Retries are the most popular resilience pattern in distributed systems—and the most common way to turn a small wobble into a full-blown outage.

When a single service retries a failing dependency with failure probability `r` up to 3 times (4 total attempts), every incoming request generates an average of:

```text
1 + r + r² + r³   calls to the dependency
```

At `r = 0.40`, that is `1 + 0.40 + 0.16 + 0.064 = 1.624×` normal traffic. And that is only **one hop**. If two layers in a call chain each allow `R` retries, a single struggling leaf service gets hammered by up to `(1 + R) × (1 + R)` requests per user click—multiplicative `N × R` amplification across every hop.

```text
storefront ──▶ checkout ──(attempt 1: 5xx)──▶ payments (40% failing)
                   │─────(retry 1: 5xx)─────▶ payments
                   │─────(retry 2: 5xx)─────▶ payments
                   └─────(retry 3: 200)─────▶ payments
```

**Hypothesis:** with 3 retries enabled on `checkout`, `payments` receives at most **1.5×** as many requests as `checkout` receives orders, even when **40%** of `payments` calls fail.

## Measuring load amplification

Instead of customer success rate, this experiment tracks the **amplification ratio**—how many `/charge` calls `payments` absorbs for every `/checkout` request `checkout` handles:

```promql
sum(rate(http_server_request_duration_seconds_count{service_name="payments",http_route="/charge"}[30s]))
/
sum(rate(http_server_request_duration_seconds_count{service_name="checkout",http_route="/checkout"}[30s]))
```

## What to watch on the live chart

1. **Baseline (40 s):** the ratio sits right around **1.0** (one payment call per checkout).
2. **Fault injection (60 s):** `payments` fails 40% of calls and `checkout` retries up to 3 times immediately with no backoff. Watch the ratio jump past the dashed **1.5×** limit (abort is at **4.0×**).
3. **Recovery (40 s):** once the fault clears, retries stop and the ratio drops back to `1.0`.

> [!WARNING]
> While the fault is running, open **Grafana Explore** and check `storefront`'s checkout success rate too. Compared to the previous blast-radius experiment, customers barely notice—even though `payments` is failing *more* often (40% vs 30%). That's the trap: in a real overload, the extra 60%+ retry traffic pushes `payments` even slower, which causes timeouts, which triggers *more* retries—a **retry storm**.

Once recovery completes, answer the questions below.

