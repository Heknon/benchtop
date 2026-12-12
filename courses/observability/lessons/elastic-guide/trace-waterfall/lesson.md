---
title: Reading a trace waterfall
summary: Open one checkout trace in Kibana and work out where its time goes.
kind: quiz
minutes: 7
concepts: [trace waterfall, span, critical path, labels]
assumes: [Kibana APM transactions]
sources:
  - "backends/elastic/plugin.yaml"
  - "backends/elastic/collector.yaml"
tools: ["elastic:apm"]
quiz:
  questions:
    - id: services
      prompt: "Open a `POST /api/checkout` trace from **storefront**. Not counting `loadgen`, how many services take part? (a number)"
      input: text
      answer: "4"
      explanation: "storefront → checkout → inventory and payments (plus loadgen at the root if you view the full trace: its client span starts it all). Each appears as its own transaction in the waterfall, nested under the client span that called it."
      hint: Count the distinct service names (the coloured legend above the waterfall).
    - id: slowest-span
      prompt: "In a typical successful checkout, which span inside **checkout's** work takes the longest?"
      options:
        - {id: price, label: "price-order"}
        - {id: reserve, label: "The call to inventory (POST /reserve)"}
        - {id: charge, label: "The call to payments (POST /charge)"}
      answer: charge
      explanation: "The payment call dominates: payments waits 60-120 ms on its (simulated) provider in `provider.authorize`. Pricing takes a few milliseconds and the stock reservation about 40 ms."
      hint: Compare the bar lengths of the spans directly under checkout's transaction.
    - id: provider
      prompt: "Expand the payments transaction. What is the name of the span that talks to the payment provider?"
      input: text
      answer: provider.authorize
      explanation: "`provider.authorize` is a client span created by hand in the payments service. It's also where card declines are recorded as exceptions."
      hint: It's the child of payments' `POST /charge` transaction.
    - id: order-id
      prompt: "Click checkout's transaction and open its metadata. Under which field is the order id (`app.order.id` in the code) stored?"
      options:
        - {id: labels, label: "labels.app_order_id"}
        - {id: attr, label: "attributes.app.order.id"}
        - {id: order, label: "order.id"}
        - {id: tx, label: "transaction.id"}
      answer: labels
      explanation: "Attributes without an ECS equivalent become `labels.*`, with dots replaced by underscores. Numeric attributes go to `numeric_labels.*` instead, like `numeric_labels.app_order_total` on the price-order span."
      hint: Look for fields starting with `labels.` in the transaction's metadata tab.
hints:
  - "Go to **APM → Services → storefront → Transactions → `POST /api/checkout`**, then scroll down to **Trace sample**."
  - "Use the sample arrows to pick a healthy (non-failed) checkout trace, and click **View full trace** if you want to see the root caller above `storefront`."
  - "Click any transaction or span row to open its details drawer; custom string attributes live under **Metadata** as `labels.*`."
---

An aggregate latency chart tells you *that* an endpoint takes 150 ms. It does not tell you whether those 150 ms went into JSON serialization, a slow SQL query, or waiting on a downstream API. For that, you open a single **trace waterfall**.

## Reading the timeline

A waterfall plots one request across time. Every row is either a **transaction** (colored by service) or a child **span** indented beneath its parent. Consider a typical multi-service request:

```text
time ────────────────────────────────────────────────────────────────►
[gateway] POST /orders (transaction)         |████████████████████████| 140 ms
  ├─ validate-cart (internal span)           |██| 10 ms
  ├─ (uninstrumented gap)                      |██| 10 ms
  ├─ HTTP POST billing/charge (client span)      |████████████| 60 ms
  │   └─ [billing] POST /charge (tx)              |██████████| 50 ms
  │       └─ fraud.check (client span)              |███████| 35 ms
  └─ HTTP POST shipping/label (client span)                  |████████| 60 ms
```

Four patterns tell you almost everything you need to know about performance:

1. **Sequential vs. parallel work**: When one bar starts right after another ends (like `billing/charge` followed by `shipping/label`), those calls ran sequentially and their durations add up. Overlapping bars ran concurrently.
2. **Gaps**: Blank space inside a transaction that isn't covered by any child span is **self-time**—either the service's own CPU work, lock/queue contention, or a library call that nobody instrumented.
3. **The critical path**: The chain of dependent spans that determines total wall-clock duration. Shaving 5 ms off `validate-cart` barely moves the needle; cutting 30 ms from `fraud.check` (or running billing and shipping in parallel) directly shortens the request.
4. **Network overhead**: Notice the small margin between the caller's client span (60 ms) and the callee's server transaction (50 ms)—that difference is network transit, TLS, and framework queuing.

## Inspecting span metadata and labels

Clicking any row in the waterfall opens its detail drawer. Standard OpenTelemetry attributes are mapped to Elastic Common Schema (ECS) fields like `http.response.status_code`. Custom attributes that don't have a built-in ECS field are automatically flattened:

- String attributes (e.g. `app.tenant.id`) → `labels.app_tenant_id` (dots become underscores).
- Numeric attributes (e.g. `app.cart.items`) → `numeric_labels.app_cart_items`.

> [!TIP]
> Always check **more than one sample**. Use the arrows above the Trace sample waterfall to flip through 3–4 requests so you don't mistake a one-off cold start or card decline for typical behavior.

> [!WARNING]
> By default, Kibana anchors the waterfall on the service you navigated from. If you want to see the root caller that initiated the trace, click **View full trace** above the timeline.

## Try it

Open **Kibana APM**, navigate to **storefront → Transactions → `POST /api/checkout`**, and scroll down to **Trace sample**.

**What to look for:**
- The distinct service colors in the legend above the waterfall (note whether `loadgen` appears when you view the full trace).
- Which child spans under **checkout** run in sequence, and which bar dominates the critical path.
- The child span inside **payments** that talks to the external provider, and how custom attributes appear in **checkout's** metadata drawer.


