---
title: Error budgets
summary: Compute how much of a 99% SLO's error budget the storefront has left, and how teams use that number to decide what
  to do next.
kind: query
minutes: 10
concepts: [error budget, SLO, budget remaining, increase(), release policy]
assumes: [SLIs and SLOs, increase() on counters]
sources:
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools: ['victoriametrics:explore']
query:
  backend: victoriametrics
  language: metricsql
  range_s: 3600
  examples:
  - {label: Availability SLI over 1h, query: 'sum(increase(http_server_request_duration_seconds_count{service_name="storefront",
      http_response_status_code!~"5.."}[1h])) / sum(increase(http_server_request_duration_seconds_count{service_name="storefront"}[1h]))'}
  - {label: Failed requests in the last hour, query: 'sum(increase(http_server_request_duration_seconds_count{service_name="storefront",
      http_response_status_code=~"5.."}[1h]))'}
  - {label: Allowed failures at 99%, query: 'sum(increase(http_server_request_duration_seconds_count{service_name="storefront"}[1h]))
      * 0.01'}
checks:
- id: shape
  type: query
  title: Use a 1-hour window and divide
  must_include: ['[1h]', 5.., /]
  expect: {rows: 1}
- id: answer
  type: query
  title: Share of the storefront's 1-hour error budget left, at a 99% SLO
  reference: 1 - (1 - (sum(increase(http_server_request_duration_seconds_count{service_name="storefront", http_response_status_code!~"5.."}[1h]))
    / sum(increase(http_server_request_duration_seconds_count{service_name="storefront"}[1h])))) / (1 - 0.99)
  tolerance: 0.02
  hint: Error ratio = 1 - SLI. Budget used = error ratio / 0.01. Remaining = 1 - used.
  success: 1 means untouched, 0 means spent, below 0 means overspent. With chaos experiments running on the shared shop, a
    negative number here is quite possible.
  alternatives: ['1 - (1 - (sum(rate(http_server_request_duration_seconds_count{service_name="storefront", http_response_status_code!~"5.."}[1h]))
      / sum(rate(http_server_request_duration_seconds_count{service_name="storefront"}[1h])))) / (1 - 0.99)']
hints:
  - "First find the observed error ratio from the starter's availability SLI: `error_ratio = 1 - SLI`."
  - "Next compute the fraction of the budget spent by dividing `error_ratio` by the allowed error ratio for a 99% SLO (`1 - 0.99`, i.e. `0.01`)."
  - "Finally subtract the budget spent from `1` so `1` means untouched, `0` means exhausted, and negative numbers mean overspent: `1 - (error_ratio / allowed)`."
---

A 100% reliability target sounds noble until you try to live under it: every deploy, database migration, and dependency upgrade becomes a threat, so engineering velocity grinds to a halt. On the flip side, shipping without any reliability guardrails burns out on-call and drives users away.

An **error budget** resolves that tension with arithmetic. If your SLO is **99%**, you have explicitly agreed that **1%** of requests may fail over the window. That 1% is a budget to be spent intentionally—on feature launches, experiments, and planned risk—not hoarded at 100%.

## The error-budget math

```text
  allowed error ratio = 1 - SLO                             # 0.01 for 99%, 0.001 for 99.9%
  observed error ratio = 1 - SLI                            # share of requests that failed
  budget used          = observed error ratio / allowed
  budget remaining     = 1 - budget used                    # 1 = untouched, 0 = spent, < 0 = overspent
```

### Worked example (99.9% SLO over 30 days)

- **Allowed error ratio:** `1 - 0.999 = 0.001` (0.1% of requests, or **43.2 minutes** of complete outage).
- **Scenario A:** Observed error ratio is **0.04%** (`0.0004`). Budget used = `0.0004 / 0.001 = 0.40` (40%). **Budget remaining = `0.60`** (60% left—keep shipping).
- **Scenario B:** A bad deploy pushes errors to **0.15%** (`0.0015`). Budget used = `0.0015 / 0.001 = 1.50`. **Budget remaining = `-0.50`** (overspent by 50%—trigger the freeze policy).

## How teams turn the number into action

| Budget remaining | What it means | Pre-agreed engineering action |
| --- | --- | --- |
| **> 50%** | Healthy headroom | Ship features normally, run migrations, run chaos experiments |
| **10% – 50%** | Burning faster than planned | Slow high-risk changes; prioritize reliability fixes from recent incidents |
| **<= 0%** | Budget exhausted | Pause feature launches (fixes and rollbacks only) until the rolling window recovers |

The policy only works if Product and Engineering sign off on it **before** an outage empties the budget.

## Parallel example in MetricsQL

Here is how you compute remaining error budget for a different service (`payments`) with a **99.5% SLO** (`allowed = 1 - 0.995 = 0.005`) over 1 hour:

```metricsql
# Parallel example: remaining 1h error budget for `payments` at 99.5% SLO
1 - (
  1 - (
    sum(increase(http_server_request_duration_seconds_count{service_name="payments", http_response_status_code!~"5.."}[1h]))
      /
    sum(increase(http_server_request_duration_seconds_count{service_name="payments"}[1h]))
  )
) / (1 - 0.995)
```

> [!WARNING]
> **Two common formula mistakes:**
> 1. **Dividing the SLI instead of `(1 - SLI)`** by the allowed error ratio—that divides `~0.99` by `0.01` and produces `~99`, not the budget used.
> 2. **Returning `budget used` instead of `1 - budget used`**, which flips the sign of healthy vs. exhausted.

> [!NOTE]
> Production SLOs use a 28- or 30-day rolling window. Because this lab's metrics only span a few hours, the query uses `[1h]`. In production, the math is identical—just swap `[1h]` for `[30d]`.

## Try it

The starter query already computes `storefront`'s 1-hour availability SLI (`good / total`). Wrap it so the query returns the **share of the 1-hour error budget remaining** for a **99% SLO**.

**What to look for:** A single scalar row: `1` means zero 5xx errors in the last hour, `0` means the 1% budget is completely used up, and a negative number means the storefront is over budget (which can happen if chaos faults are running in the shared lab).

