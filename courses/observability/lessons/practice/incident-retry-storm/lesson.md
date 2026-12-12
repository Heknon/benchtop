---
title: Who's flooding payments?
summary: Payments traffic tripled and payments is slow, but customer traffic is flat.
kind: incident
minutes: 15
concepts:
- investigation
- metrics
assumes:
- MetricsQL basics
- RED method
sources:
  - "scenarios/shop/app.py#apply_chaos"
  - "scenarios/shop/app.py#checkout"
  - "scenarios/shop/app.py#set_chaos"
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
      payments:
        error_rate: 0.35
      checkout:
        retries: 3
hints:
- "Compare `sum by (service_name) (rate(http_server_request_duration_seconds_count[1m]))` across all services. Notice which service's rate climbs while edge traffic stays flat."
- "Compare the overloaded service's request rate against its direct caller's request rate. What was their ratio before the incident vs now?"
- "Split `payments` requests by `http_response_status_code`: rising 5xx alongside an elevated calls-per-order ratio points straight to unthrottled retries."
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the problem start? (to the minute)
    tolerance_s: 60
    hint: "Plot `payments` request rate (or the ratio of `payments` to `checkout` requests) with a `1m` rate window and find the minute it jumps above baseline."
  - id: cause
    prompt: Payments returns some errors, but that alone doesn't explain the surge. Which service's behaviour turns those errors into extra load?
    options:
    - id: storefront
      label: '`storefront`'
    - id: checkout
      label: '`checkout`'
    - id: inventory
      label: '`inventory`'
    - id: payments
      label: '`payments`'
    answer: checkout
    explanation: "`payments` started returning errors, but `checkout` is what turned those errors into a traffic surge. Because `checkout` is the direct caller holding the retry policy, its behavior—not external traffic—amplified the load."
    hint: "Ask which upstream service directly calls `payments` and decides how many attempts each order makes."
  - id: mechanism
    prompt: What is happening?
    options:
    - id: retries
      label: Checkout retries failed payment calls with no backoff, multiplying load on payments
    - id: attack
      label: External traffic is hitting payments directly
    - id: loadgen
      label: The load generator sent more traffic
    - id: leak
      label: Payments is leaking memory
    answer: retries
    explanation: "When `payments` began failing 35% of calls, `checkout` immediately retried up to 3 times with zero backoff, pushing calls per checkout from `1.0` to `1 + 0.35 + 0.35² + 0.35³ ≈ 1.52×`. On-call takeaway: when downstream RPS climbs while edge RPS is flat, suspect internal retry amplification before a DDoS—and guard against it with backoff, jitter, and retry budgets."
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that returns how many payments calls each checkout makes right now.
    must_include:
    - payments
    - checkout
    expect:
      value:
        gt: 1.3
        lt: 1.9
    hint: Divide payments' request rate by checkout's request rate (route `/checkout`).
    placeholder: sum(rate(...payments...[5m])) / sum(rate(...checkout...[5m]))
    explanation: "Dividing `payments` `/charge` rate by `checkout` `/checkout` rate quantifies the exact amplification factor (>1.3× instead of the healthy 1.0×), giving the post-mortem hard proof of internal retry amplification."
    must_match:
    - pattern: \b(rate|increase|irate)\s*\(
      message: These are counters; take their `rate()` over a short window first, or the result is a total since each process started.
    mistakes:
    - pattern: by\s*\(\s*service_name
      message: 'That lists each service''s rate. The question asks for one number: payments calls divided by checkout requests.'
    - pattern: service_name\s*=~\s*"[^"]*\|
      message: The regex mixes payments and checkout in one sum. Divide payments' rate by checkout's.
    - pattern: http_client
      message: Checkout's client metric counts all its outbound calls, inventory included. Count requests payments receives.
---

**#payments-oncall, 03:17**: *"Our request rate is way up and latency with it. Storefront says their traffic is normal. Are we under attack?"*

It is 3 a.m. and the first instinct in the room is "DDoS." Your job is to verify with data before anyone starts blocking IPs or scaling the wrong tier.

## Your mission

Investigate this incident using **metrics only** (Grafana dashboards, Explore, and MetricsQL). Logs and traces are off-limits.

1. Press **Start incident**. Traffic runs normally at first, then something shifts partway through the 15-minute window.
2. Determine **when** it started (to the minute), **which service** is driving the surge, and **what mechanism** is causing it.
3. Prove the magnitude of the problem with a MetricsQL query.

## How to investigate a traffic-mismatch incident

When a downstream service's request rate surges while customer-facing edge traffic stays flat, test two competing hypotheses:

1. **External / rogue traffic** hitting the service directly, bypassing the edge.
2. **Internal amplification** — an upstream caller suddenly making *more* calls per request than usual (a fan-out regression, a loop, or a retry storm).

Work through the signals in order:

- **Compare request rates across every service:** plot `rate()` grouped by `service_name`. Which services stay flat and which one diverges?
- **Check the caller-to-callee ratio:** in a healthy shop, the ratio of requests between a downstream service and its direct caller stays steady. If that ratio jumps above `1.0` at the exact moment traffic rises, the extra load is coming from *inside* the system.
- **Inspect status codes on the hot service:** split the overloaded service's requests by `http_response_status_code`. A surge of 5xx errors coinciding with extra requests is a strong clue about *why* callers are sending more traffic.
- **Sharpen the timestamp:** use a **`[1m]` rate window** to pinpoint the exact minute the ratio leaves its baseline.

> [!TIP]
> Do not assume the service with the loudest alert is the only actor. Separate *who is taking the heat* from *who is generating the extra calls*. Try investigating before opening the hints below.

