---
title: Find the slow service
summary: Something made the shop slow. Use Grafana to find which service is the cause, not just a victim.
kind: quiz
minutes: 10
concepts: [latency investigation, upstream vs downstream, histogram buckets]
assumes: [histogram_quantile, Grafana dashboards]
sources:
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools: ["victoriametrics:dashboards", "victoriametrics:explore"]
scenario:
  chaos:
    inventory: {latency_ms: 700}
  note: One of the shop's services now has a problem. The other faults have been cleared. Give it a minute or two to show up in the graphs.
quiz:
  questions:
    - id: culprit
      prompt: Which service is the **source** of the slowdown?
      options:
        - {id: storefront, label: storefront}
        - {id: checkout, label: checkout}
        - {id: inventory, label: inventory}
        - {id: payments, label: payments}
      answer: inventory
      explanation: "storefront, checkout and inventory all got slower, but inventory is the one that calls nobody: its own time went up. storefront and checkout are only waiting for it."
      hint: Several services look slow. Which one is slow without calling anything else?
    - id: bucket
      prompt: "Between which bucket boundaries does the culprit's **p95** server latency fall now?"
      options:
        - {id: b1, label: "100 ms – 250 ms"}
        - {id: b2, label: "250 ms – 500 ms"}
        - {id: b3, label: "500 ms – 750 ms"}
        - {id: b4, label: "750 ms – 1 s"}
        - {id: b5, label: "1 s – 2.5 s"}
      answer: b4
      explanation: "The fault adds 700 ms ± 30% to every request, and the database adds 25–55 ms, so most requests land between about 0.5 and 0.97 s. The slowest 5% sit in the 750 ms – 1 s bucket."
      hint: "Look at `histogram_quantile(0.95, sum by (le) (rate(http_server_request_duration_seconds_bucket{service_name=\"...\"}[2m])))` and compare it with the bucket list from the percentiles lesson."
    - id: routes
      prompt: Which of the culprit's routes are slow?
      options:
        - {id: stock, label: "Only GET /stock"}
        - {id: reserve, label: "Only POST /reserve"}
        - {id: both, label: "Both of its routes"}
      answer: both
      explanation: "Both inventory routes are slow, so it's the whole service (here: an injected delay before every request), not one slow query."
      hint: "Add `http_route` to the `by` clause of your p95 query."
    - id: checkout-why
      prompt: "storefront's `POST /api/checkout` is slower too. Why?"
      options:
        - {id: own, label: storefront itself got slower}
        - {id: chain, label: "It waits for checkout, which waits for inventory's /reserve"}
        - {id: payments, label: payments is slow}
        - {id: load, label: There is more traffic}
      answer: chain
      explanation: "Latency adds up along the call chain: storefront → checkout → inventory. `http_client_request_duration_seconds` with `server_address=\"inventory\"` on checkout shows exactly that wait."
      hint: "Compare checkout's client metric (`http_client_request_duration_seconds_bucket{service_name=\"checkout\"}`) by `server_address`."
hints:
  - 'Start on the **Signal Shop · overview** dashboard (or your own dashboard) and look at p95 server latency per service — notice how multiple services spiked together.'
  - 'A slow downstream service drags up every caller above it. Use `http_client_request_duration_seconds_bucket` grouped by `server_address` to see which dependency callers are waiting on.'
  - 'Once you isolate the culprit, add `http_route` to `sum by (le, http_route)` on its server bucket metric to see whether one route or the whole service is affected.'
---

Someone pings the channel: *"the shop feels slow."* You open the latency dashboard and three different services are all spiking at once. Page all three teams and you've just created noise.

In a microservice call graph, **upstream callers inherit downstream latency**. A caller's server latency (`http_server_request_duration_seconds`) measures total wall-clock time to answer a request — including every millisecond spent waiting on downstream services:

```text
storefront ──▶ checkout ──▶ inventory   (leaf: calls no HTTP services)
     │              └─────▶ payments    (leaf: calls no HTTP services)
     └────────────────────▶ inventory
```

Your job is to separate the **source** of the slowdown from the **victims** waiting on it. The fault is already active in the lab — give it a minute to appear in the graphs.

## A 4-step triage method

1. **Start wide.** Open **Signal Shop · overview** (under **Dashboards → Signal Lab**) or your own dashboard from the previous lesson and look at p95 server latency per `service_name`. Expect more than one line to climb.
2. **Follow the client wait.** In **Grafana Explore**, query outgoing client latency grouped by `server_address` for an affected caller:
   ```promql
   histogram_quantile(0.95, sum by (le, server_address) (rate(http_client_request_duration_seconds_bucket{service_name="checkout"}[2m])))
   ```
   Whichever `server_address` jumped is the dependency slowing that caller down.
3. **Confirm the culprit is slow on its own.** Walk down the call tree until you reach a service whose own server latency spiked without waiting on any slow downstream HTTP call.
4. **Check the blast radius by route.** Add `http_route` to `sum by (le, http_route)` on the culprit's server histogram. One slow route points to a specific endpoint or query; *every* route slowing down equally points to a service-wide bottleneck (CPU, GC, lock contention, or here, an injected delay).

### Common traps

- **Blaming the entry point.** `storefront` is almost always the slowest service in raw milliseconds because it sits at the top of the call chain and absorbs every downstream hop. Highest absolute latency ≠ root cause.
- **Trusting a `[5m]` window during a fresh incident.** A 5-minute `rate()` window blends pre-fault fast requests with post-fault slow requests for five full minutes, making the spike look smaller than it is.

> [!TIP]
> Drop your rate window to `[1m]` or `[2m]` and zoom Grafana to **Last 5 minutes** so the new latency shows up sharply without waiting on stale history.

> [!NOTE]
> When you finish, click **Clear faults** in the Scenario drawer (or switch to another lesson) to return the shop to normal speed.

## Try it

Use **Signal Shop · overview** and **Grafana Explore** to pinpoint the culprit, measure its p95 bucket, check its routes, and trace how the slowdown reaches `storefront`.

### What to look for

Compare each service's server p95 against its outgoing client p95 by `server_address`. The service that everyone is waiting on — and that isn't waiting on anyone else — is your root cause.
