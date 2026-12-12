---
title: Blast radius
summary: Inject errors into payments and find every service that felt it.
kind: experiment
minutes: 8
concepts: [blast radius, error propagation, dependencies]
assumes: [Your first experiment, Error ratios]
sources:
  - "scenarios/shop/app.py#apply_chaos"
  - "scenarios/shop/app.py#set_chaos"
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools: ["victoriametrics:explore", "victoriametrics:dashboards"]
experiment:
  hypothesis: Storefront checkout success stays above 90% when 30% of payment calls fail.
  steady_state:
    backend: victoriametrics
    query: sum(rate(http_server_request_duration_seconds_count{service_name="storefront",http_route="/api/checkout",http_response_status_code="200"}[30s])) / sum(rate(http_server_request_duration_seconds_count{service_name="storefront",http_route="/api/checkout"}[30s]))
    label: storefront checkout success ratio
    direction: below
    threshold: 0.9
    abort_at: 0.4
  baseline_s: 40
  inject: {payments: {error_rate: 0.3}}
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
      explanation: "Nothing between storefront and payments isolates or absorbs the failure, so roughly 30% of checkouts fail right along with payments—dropping the success ratio well below the 0.90 hypothesis line."
    - id: services
      prompt: Which services returned server errors (5xx) during the fault? Select all that apply.
      multiple: true
      options:
        - {id: payments, label: "`payments`"}
        - {id: checkout, label: "`checkout`"}
        - {id: storefront, label: "`storefront`"}
        - {id: inventory, label: "`inventory`"}
      answer: [payments, checkout, storefront]
      explanation: "Synchronous errors travel straight up the call chain: payments fails, checkout has no fallback so it returns 5xx, and storefront passes that failure on to the customer. Inventory sits on a separate branch and never calls payments, so it stays clean."
    - id: shrink
      prompt: Which change would shrink this blast radius most?
      options:
        - {id: fallback, label: "Checkout accepts the order and charges asynchronously, retrying later"}
        - {id: bigger, label: "More replicas for storefront"}
        - {id: timeout, label: "A longer timeout on storefront → checkout"}
      answer: fallback
      explanation: "Decoupling the user's synchronous request from a flaky dependency breaks the propagation path. Adding storefront replicas or stretching timeouts only lets more callers sit around waiting for the same 5xx."
---

A fault almost never stays contained to the service where it starts. Every synchronous caller has to make a decision when a dependency fails: pass the error upstream, retry it, or degrade gracefully. The full set of services, routes, and customers that feel the impact is the **blast radius**.

```text
               ┌──▶ inventory   (catalog & stock — separate branch)
storefront ────┤
               └──▶ checkout ──▶ payments   (30% errors injected here)
```

In real systems, you always start chaos experiments with the **smallest blast radius** that can still teach you something—one dependency, a fraction of requests, a short window. Testing at 30% error rate for 60 seconds exposes which callers lack isolation *before* a 100% outage teaches you the hard way at 3 a.m.

**Hypothesis:** `storefront` checkout success stays above **90%** even when **30%** of `payments` calls fail.

## Measuring what the customer sees

Instead of watching `payments` directly, the steady-state query measures the **customer-facing success ratio** on `storefront`:

```promql
sum(rate(http_server_request_duration_seconds_count{service_name="storefront",http_route="/api/checkout",http_response_status_code="200"}[30s]))
/
sum(rate(http_server_request_duration_seconds_count{service_name="storefront",http_route="/api/checkout"}[30s]))
```

Because this is a success ratio, **lower is worse**:

- **Baseline (40 s):** the line should sit near `1.0` (100% of checkouts returning HTTP 200).
- **Fault injection (60 s):** `payments` returns 5xx on 30% of calls. Watch how far the `storefront` ratio drops below the dashed **0.90 hypothesis line**—and whether it stays clear of the red **0.40 abort line**.
- **Recovery (40 s):** once the fault lifts, verify the success ratio climbs cleanly back to `1.0`.

> [!TIP]
> While the fault is active, open the **Signal Shop · overview** dashboard in Grafana and watch the error panels across all four services. Map out which services emit 5xx responses and which stay flat—that difference shows you the exact boundary of the blast radius.

> [!IMPORTANT]
> Notice the gap between *where the fault lives* (`payments`) and *where the customer feels it* (`storefront`). In an incident, alerts fire at the edge first; tracing the blast radius in reverse is how you find the root cause.

When the experiment finishes, use what you observed on the live chart and dashboard to answer the questions below.

