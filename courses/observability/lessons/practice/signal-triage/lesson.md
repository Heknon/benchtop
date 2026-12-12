---
title: Signal triage
summary: Twelve concrete needs. For each, pick the signal that serves it best, or decide not to record anything.
kind: quiz
minutes: 12
concepts: [signal choice, metrics vs spans vs logs, span events, baggage, profiling, cardinality, PII]
assumes: [Spans, Metrics, Structured logs]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#add_event"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/baggage/__init__.py#set_baggage"
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/_logs/_internal/__init__.py#LoggingHandler"
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
quiz:
  questions:
    - id: dashboard-rate
      prompt: "A service already runs with FastAPI auto-instrumentation. A teammate wants to add an `api.requests` counter by route and status code, for a requests-per-second dashboard."
      options: &signals
        - {id: metric, label: "A metric"}
        - {id: span, label: "A span, or an attribute on one"}
        - {id: event, label: "A span event"}
        - {id: log, label: "A log record"}
        - {id: baggage, label: "Baggage"}
        - {id: profile, label: "A profile, not span/metric/log telemetry"}
        - {id: none, label: "Nothing new: don't record it, or it's already covered"}
      answer: none
      explanation: "HTTP server auto-instrumentation already emits `http.server.request.duration`, a histogram labelled by route, method, and status code. Every histogram exports a `_count` series, so `rate(http_server_request_duration_seconds_count[5m])` already gives requests per second. Adding a custom `api.requests` counter doubles your metric series and alert surface for zero new information."
      hint: Before adding a new metric, check what series HTTP auto-instrumentation already exports for every request.
    - id: slow-query
      prompt: "A request sometimes takes 3 s. It runs about 40 SQL queries. You need to know which one took the time."
      options: *signals
      answer: span
      explanation: "Finding where time went inside a single request is what traces are built for. Database auto-instrumentation emits a client span per query with its statement and duration, so the 2.8 s offender jumps out in the waterfall. A metric only shows aggregate query latency across all requests, and logs lose the parent-child timing structure."
      hint: You are debugging one specific slow request and need the exact ordering and duration of work inside it.
    - id: tier-filter
      prompt: "You want to filter slow traces by the customer's subscription tier (free, pro, enterprise)."
      options: *signals
      answer: span
      explanation: "Attach `app.user.tier` as a span attribute on the request span. Trace backends index span attributes so you can query `duration > 1s AND app.user.tier = enterprise`. Because it has only three values, it would also be safe on a metric, but a metric cannot filter individual traces."
      hint: What piece of metadata do trace backends index for filtering slow traces?
    - id: cache-miss
      prompt: "During a request, the cache sometimes misses and falls back to the database. You want to see exactly when it happened on the trace timeline, with the cache key's namespace."
      options: *signals
      answer: event
      explanation: "A span event marks a zero-duration timestamped moment inside an existing span, with its own attributes (`span.add_event(\"cache.miss\", {\"app.cache.namespace\": ns})`). Creating a child span for a sub-millisecond in-memory check adds unnecessary span overhead, while a log sits outside the waterfall timeline unless explicitly joined. (If you also want miss rate over time, pair it with a metric.)"
      hint: It is a point in time rather than a duration, and you want it pinned directly onto the request waterfall.
    - id: tenant
      prompt: "The edge gateway knows the tenant id. Five services further down the call chain each need to put it on their own spans."
      options: *signals
      answer: baggage
      explanation: "Baggage is key-value context propagated in request headers across process boundaries. Downstream services read it and copy it onto their own spans (often via a baggage span processor). A span attribute stays local to the service that set it. Because baggage rides on every outbound HTTP/gRPC header, keep it tiny and never put secrets or PII in it."
      hint: Span attributes stay in the process that set them. What mechanism carries context across service hops?
    - id: cpu
      prompt: "One span takes 2 s on its own: it calls no other service and no database. The pod's CPU is at 90%. Which function is burning it?"
      options: *signals
      answer: profile
      explanation: "A continuous CPU profiler (like Pyroscope or `py-spy`) samples call stacks at low overhead and shows the exact hot functions. Wrapping internal functions in manual spans until you stumble on the culprit is slow, adds observer effect, and floods your trace backend with micro-spans."
      hint: The trace already narrowed the problem to one span. Now you need function-level visibility inside the runtime.
    - id: bodies
      prompt: "Someone proposes recording the full request and response body of every API call as span attributes, in case they're needed."
      options: *signals
      answer: none
      explanation: "Recording full payloads 'just in case' explodes ingestion costs, gets truncated by SDK attribute length limits anyway, and almost always leaks PII, tokens, or credentials into a telemetry store with broad read access. Instead, extract the specific safe facts you actually query—such as `http.request.body.size`, item count, or a validation error code."
      hint: '"In case we need it" ignores both ingestion cost and data-sensitivity boundaries. What specific question would you query?'
    - id: startup-config
      prompt: "At startup, the service reads its configuration: pool size, enabled feature flags, the region. You want it on record for when behaviour changes after a deploy."
      options: *signals
      answer: log
      explanation: "Emit one structured `INFO` log at startup with those values as attributes. There is no incoming request for a span, and a metric that increments once per boot creates a dead time series (worse if timestamped). Static identity facts like `service.version` and `cloud.region` belong in resource attributes so every signal inherits them automatically."
      hint: This happens once per process boot, outside any request, and is not a numeric time series.
    - id: health-check
      prompt: "The load balancer calls `/healthz` on every pod every 2 seconds. Auto-instrumentation creates a span for each call."
      options: *signals
      answer: none
      explanation: "Health probes every 2 seconds generate 43,200 spans per pod per day—often more than real traffic on quiet services—while answering nothing the load balancer does not already track. Drop them at the source (`OTEL_PYTHON_FASTAPI_EXCLUDED_URLS=healthz`) or filter them in the Collector."
      hint: Ask who reads `/healthz` traces during an incident and whether the load balancer already tracks probe failures.
    - id: cart-size
      prompt: "Product wants the distribution of cart sizes across all checkouts. Support wants the cart size of one customer's slow checkout. Choose every signal you need."
      multiple: true
      options: *signals
      answer: [metric, span]
      explanation: "Two distinct questions require two signals. Distribution across *all* checkouts is an unsampled aggregate—a histogram metric handles it cheaply and accurately. Inspecting *one* customer's slow checkout requires an individual trace—putting `app.cart.items` on the checkout span makes it visible there. Aggregating spans for product analytics is expensive and skewed by trace sampling."
      hint: "Separate the two audiences: one asks about all checkouts in aggregate, the other asks about a single checkout."
    - id: bad-record
      prompt: "A batch job processes 10,000 records under one `import batch` span. One record is malformed and skipped. You want to know which, and why. Choose every signal that fits."
      multiple: true
      options: *signals
      answer: [event, log]
      explanation: "Both a correlated `WARNING` log (with the record id and parse error) and a span event on the `import batch` span work well. A log survives trace sampling and is easy to search across runs; a span event places the failure directly on the batch timeline. Never emit 10,000 child spans—one per record—just to catch occasional bad rows."
      hint: Avoid creating 10,000 child spans. What lets you attach a single anomaly to the existing batch context?
    - id: email
      prompt: "Support wants to find a customer's traces. Someone suggests putting the customer's email address on every span."
      options: *signals
      answer: none
      explanation: "Never put raw email addresses in telemetry. Telemetry backends rarely support per-user GDPR/CCPA erasure and usually have wider internal access than your user database. Record an internal, pseudonymous identifier like `app.user.id` instead; support can resolve email -> user id in the admin tool."
      hint: How can support look up a customer's traces without copying personal data into your telemetry store?
hints:
  - "Start by asking whether the question is about **all** requests (metric) or **one** request (span/event/log)."
  - "Check whether the data is already emitted by auto-instrumentation, or whether recording it introduces PII or noise—several answers are 'nothing new'."
  - "Remember that baggage carries context across services (it isn't stored telemetry by itself), and profiling answers CPU/memory hotspots inside a single span."
---

Most teams don't suffer from too little telemetry—they drown in the wrong kind. Someone adds a custom counter that duplicates an auto-instrumented histogram. Someone else wraps a 10,000-item loop in child spans, or dumps full request payloads onto traces "just in case." The bill climbs, queries time out, and during an actual outage nobody can find the one signal that answers the question.

Knowing the SDK API for metrics, spans, and logs is the easy part. Senior-level observability is **signal triage**: matching each engineering question to the cheapest signal that answers it accurately—and knowing when to record nothing at all.

## A mental model for signal choice

Before writing a line of instrumentation, walk the question through this filter:

```text
Is this already emitted, pure noise, or sensitive PII?
  ├── YES ──> Record nothing (or drop/exclude it)
  └── NO
       ├── About ALL requests (counts, rates, percentiles, alerts)? ──> Metric
       ├── About ONE request's timing & dependencies?               ──> Span / Span attribute
       ├── A timestamped moment inside an existing span?            ──> Span event
       ├── An event with context (or outside any request)?          ──> Structured log
       ├── Data that downstream services need in their headers?     ──> Baggage
       └── Which function is burning CPU/RAM inside one span?       ──> Profiler
```

| Signal | Best for | Cost scales with | Poor fit for |
| --- | --- | --- | --- |
| **Metric** | Aggregates over **all** traffic; SLOs, alerts, long retention | Unique label combinations (cardinality) | Per-user/per-request IDs; debugging one slow call |
| **Span** | **One** request's waterfall: latency breakdown, causality, high-cardinality IDs | Requests × spans per request (usually sampled) | Exact fleet-wide totals or long-term trends |
| **Span event** | A point-in-time occurrence inside a span (retry, cache miss) | Same as spans | Work with meaningful duration (use a child span) |
| **Log** | Discrete events with rich context, including startup/background work | Byte volume | Replacing trace waterfalls or high-frequency counters |
| **Baggage** | Propagating small key-value context across service hops | Header size on every outbound call | Large payloads, secrets, or anything you expect to be stored automatically |
| **Profile** | Function-level CPU and memory hotspots inside a process | Stack sampling rate | Cross-service latency or business-level filtering |

> [!WARNING]
> **"Just in case" is the most expensive phrase in observability.** Every span attribute, log line, and metric label has an ongoing storage, query, and compliance cost. If you cannot name the question it answers—or who will read it—don't emit it.

## Common traps to watch for

- **Duplicating auto-instrumentation.** HTTP and RPC libraries already emit duration histograms whose `_count` series gives you request rate by route and status code. Adding a hand-rolled request counter doubles cardinality for no new insight.
- **Using traces for aggregates (or metrics for single requests).** Traces are typically head- or tail-sampled, so summing spans gives inaccurate business totals. Conversely, putting `user_id` or `order_id` on a metric explodes your time-series database.
- **Leaking PII into telemetry.** Emails, credit cards, and raw request bodies belong in access-controlled application stores, not in a shared observability backend where deletion requests are painful. Use opaque internal IDs instead.

> [!TIP]
> Sometimes one feature has **two** audiences—for example, Product wants an aggregate distribution while Support wants to inspect a single customer's request. That is not duplication; it is two genuinely different questions needing two signals.

## Try it

Work through the 12 scenarios below. Each describes a concrete engineering request you will encounter in real code reviews.

**What to look for:** Pay close attention to whether the question asks about *one* request or *all* requests, whether the data is already covered by existing instrumentation, and whether a few scenarios legitimately require **more than one** signal (those questions explicitly tell you so).

