---
title: Abort conditions
summary: Watch an experiment stop itself when customers start to feel it.
kind: experiment
minutes: 8
concepts: [abort conditions, saturation, connection pools]
assumes: [Your first experiment]
sources:
  - "scenarios/shop/app.py#_observe_pool"
  - "scenarios/shop/app.py#set_chaos"
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools: ["victoriametrics:explore"]
experiment:
  hypothesis: Storefront p95 stays under 1 s when the inventory database pool shrinks to 1 connection under 12 requests per second.
  steady_state:
    backend: victoriametrics
    query: histogram_quantile(0.95, sum by (le) (rate(http_server_request_duration_seconds_bucket{service_name="storefront"}[30s])))
    label: storefront p95 (s)
    threshold: 1.0
    abort_at: 1.5
  baseline_s: 30
  inject: {inventory: {pool_size: 1}}
  load: 12
  duration_s: 90
  recovery_s: 40
quiz:
  questions:
    - id: outcome
      kind: outcome
      prompt: How did the experiment end?
      options:
        - {id: held, label: "Hypothesis held"}
        - {id: rejected, label: "Hypothesis rejected, but ran to the end"}
        - {id: aborted, label: "Aborted: the abort condition fired and the fault was removed"}
      explanation: "The abort line is a hard contract you set before injecting anything. Once storefront p95 crossed 1.5 s, automation pulled the fault immediately—no human debate, no waiting for the 90 s timer."
    - id: signal
      prompt: Which metric shows the *cause* rather than the symptom? Check in Grafana.
      options:
        - {id: pending, label: "`db_client_connection_pending_requests` for inventory"}
        - {id: latency, label: "Storefront p95 latency"}
        - {id: errors, label: "Storefront error rate"}
      answer: pending
      explanation: "Requests queued waiting for the single database connection. That queue depth is saturation—the S in the USE method—and it spikes before upstream latency catches up."
    - id: errors
      prompt: Did the shop return errors during the fault?
      options:
        - {id: "no", label: "Barely: requests waited instead of failing"}
        - {id: "yes", label: "Yes, most requests failed"}
      answer: "no"
      explanation: "Pool saturation manifests as climbing latency long before timeouts or 5xx errors appear. If your only safety net is an error-rate alert, you will miss saturation until queues have already backed up across the whole stack."
---

Every chaos experiment carries a risk that your hypothesis is not just wrong—it is *dangerously* wrong. That is why every experiment needs an **abort condition**: an automated kill-switch you agree on *before* starting.

Two rules make abort conditions actually protect production:

1. **Automated, not manual:** when a graph spikes, humans hesitate ("maybe it'll settle down in 10 seconds"). Automated checks pull the fault the instant the threshold trips.
2. **Stricter than customer pain:** set the abort line well below your full outage threshold so you stop while impact is still minor and reversible.

**Hypothesis:** `storefront` p95 stays under **1.0 s** when `inventory`'s database connection pool shrinks to **1 connection** under **12 req/s**.

## Why saturation escalates fast

When you inject a fixed 300 ms delay, latency steps up to a flat plateau. **Saturation** behaves differently. With only one database connection serving 12 requests per second, requests arrive faster than the single connection can drain them:

```text
incoming requests (12/s) ──▶ [ pending queue grows... ] ──▶ 1 DB connection
```

Requests do not immediately error out—they *wait*. As the queue grows, wait time compounds, holding upstream handlers open in `checkout` and `storefront` until p95 latency runs away.

## What to watch on the live chart

The steady-state query tracks `storefront` p95 latency, with a dashed **1.0 s** hypothesis limit and a solid red **1.5 s** abort line:

1. **Baseline (30 s):** normal traffic and low, flat p95.
2. **Fault + load spike (up to 90 s):** traffic jumps to 12 req/s and `inventory`'s DB pool drops to 1. Watch the curve climb past the 1.0 s dashed line and keep rising until it hits the red **1.5 s** abort line.
3. **Automatic abort & recovery (40 s):** the moment the abort fires, the lab restores the pool immediately—cutting the fault short—and you watch the backlog drain back to baseline.

> [!NOTE]
> While the experiment runs, open **Grafana Explore** and query `db_client_connection_pending_requests` alongside `storefront` error rate. Notice two things: the pending-request queue spikes *before* `storefront` p95 peaks, and HTTP 5xx errors barely move.

Once the recovery phase finishes, answer the questions below.

