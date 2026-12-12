---
title: All green, revenue down
summary: Finance reports revenue is down sharply. Every engineering dashboard is green.
kind: incident
minutes: 15
concepts:
- investigation
- metrics
assumes:
- MetricsQL basics
- RED method
sources:
  - "scenarios/shop/app.py#start_checkout"
  - "scenarios/shop/app.py#set_chaos"
  - "scenarios/shop/app.py:238"
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools:
- victoriametrics:dashboards
- victoriametrics:explore
incident:
  duration_s: 900
  metrics_only: true
  timeline:
  - at: 0
    load: 5
  - at:
      min: 150
      max: 420
    fault: true
    set:
      storefront:
        empty_cart_rate: 0.5
hints:
- "HTTP RED metrics look completely healthy. Browse `shop_*` business metrics in Grafana Explore to see what actually dropped."
- "Compare the rate of successful checkouts (`shop_checkouts_total{outcome=\"ok\"}`) against the rate of recorded orders (`shop_order_value_USD_count`)."
- "Checkouts still succeed without producing orders—ask which service builds and submits the cart payload to checkout."
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the problem start? (to the minute)
    tolerance_s: 60
    hint: "Plot `rate(shop_order_value_USD_count[1m])` (or orders per successful checkout) and mark the exact minute it drops below its baseline band."
  - id: cause
    prompt: Which service is the root cause, not just where the symptom shows?
    options:
    - id: storefront
      label: '`storefront`'
    - id: checkout
      label: '`checkout`'
    - id: inventory
      label: '`inventory`'
    - id: payments
      label: '`payments`'
    answer: storefront
    explanation: "`storefront` is the root cause: it began submitting empty carts to `checkout`. `checkout` treated an empty cart as a valid no-op and returned HTTP 200, which is why neither `checkout` nor `payments` raised an error."
    hint: "Think about which service owns the user's cart before sending a checkout request downstream."
  - id: mechanism
    prompt: What is happening?
    options:
    - id: empty
      label: Storefront sends empty carts to checkout, which succeeds without placing an order
    - id: traffic
      label: Fewer customers are visiting
    - id: payments
      label: Payments declines more cards
    - id: latency
      label: Customers give up because the site is slow
    answer: empty
    explanation: "Half of `storefront`'s checkout requests now carry an empty cart. `checkout` happily returns HTTP 200 (`outcome=\"ok\"`) without charging a card or creating an order, so `shop_order_value_USD_count` drops by ~50% while all RED dashboards stay green. On-call takeaway: HTTP 200 does not guarantee business correctness—alert on business funnel ratios (orders per checkout, revenue per minute), not just 5xx."
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query for the share of successful checkouts that actually produced an order.
    must_include:
    - shop_order_value
    - shop_checkouts_total
    expect:
      value:
        gt: 0.2
        lt: 0.8
    hint: Divide the rate of `shop_order_value_USD_count` by the rate of `shop_checkouts_total{outcome="ok"}`.
    placeholder: sum(rate(shop_order_value_USD_count[5m])) / sum(rate(shop_checkouts_total{outcome="ok"}[5m]))
    explanation: "Dividing `rate(shop_order_value_USD_count[5m])` by `rate(shop_checkouts_total{outcome=\"ok\"}[5m])` directly exposes the broken funnel ratio (~0.5 instead of ~1.0)—clear, indisputable proof of a silent logic failure."
    must_match:
    - pattern: outcome\s*=\s*"ok"
      message: Divide by successful checkouts only (`outcome="ok"`).
    - pattern: \b(rate|increase|irate)\s*\(
      message: These are counters; take their `rate()` over a short window first, or the result is a total since each process started.
    mistakes:
    - pattern: \b1\s*-
      message: That's the share that went missing; the question asks for the share that produced an order.
    - pattern: http_server_request_duration
      message: HTTP requests include page views and product lookups. Compare against successful checkouts.
---

**#finance, 16:20**: *"Revenue today is down about 40% vs the same time last week. Is something broken?"*

No alerts have fired. Every engineering dashboard is green—request rates look normal, error rates are flat, and latency is fine. Yet finance is right: money has stopped coming in at the usual rate.

## Your mission

Investigate this incident using **metrics only** (Grafana dashboards, Explore, and MetricsQL). Logs and traces are off-limits.

1. Press **Start incident**. The shop runs normally at first, then something shifts partway through the 15-minute window.
2. Find **when** revenue started dropping (to the minute), **which service** is responsible, and **what mechanism** lets failures happen silently.
3. Prove the drop with a MetricsQL query comparing two stages of the business funnel.

## How to investigate an "all green" outage

HTTP 200 only means a server finished handling a request without crashing—it says nothing about whether the request did useful business work. When engineering dashboards are green and business stakeholders are alarmed, shift your investigation strategy:

- **Rule out RED regressions first:** quickly verify request rates, 5xx rates, and latency across all services. Confirm whether customer traffic actually dropped or if requests are still arriving at normal volume.
- **Switch to business metrics:** browse domain metrics in Grafana Explore (look for `shop_*` metrics). Check counters and histograms tracking checkouts, orders, and order values.
- **Compare adjacent funnel steps:** plot two consecutive steps side by side (e.g., requests vs checkouts, or successful checkouts vs completed orders). Where one curve stays flat and the next step falls off a cliff, you have found the exact seam where value is vanishing.
- **Pinpoint onset time:** apply a **`[1m]` rate window** to the metric that drops so you can read the exact minute the funnel broke.

> [!TIP]
> When nothing errors, ask *"what input could make a downstream service legally return 200 without doing the expected work?"* and trace which service produces that input. Try investigating before opening the hints below.

