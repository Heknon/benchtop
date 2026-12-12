---
title: Exploring in Grafana
summary: Use Grafana Explore's metrics and label browser to answer questions about the shop without writing much MetricsQL.
kind: quiz
minutes: 6
concepts: [Grafana Explore, label browser, client vs server metrics]
assumes: [Selecting series with label matchers]
sources:
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools: ["victoriametrics:explore", "victoriametrics:grafana"]
quiz:
  questions:
    - id: clients
      prompt: "Which services report **outgoing** HTTP calls (`http_client_request_duration_seconds_count`)?"
      multiple: true
      options:
        - {id: storefront, label: storefront}
        - {id: checkout, label: checkout}
        - {id: inventory, label: inventory}
        - {id: payments, label: payments}
        - {id: loadgen, label: loadgen}
      answer: [storefront, checkout, loadgen]
      explanation: "Only services that call other services have HTTP client metrics. inventory and payments are leaves: they serve requests but make no HTTP calls of their own (inventory's database is simulated with spans, not HTTP)."
      hint: "In Explore, pick the metric, then open the label filter for `service_name` to see which values exist."
    - id: callees
      prompt: "Which hosts does **checkout** call? Look at the `server_address` label of its client metric."
      multiple: true
      options:
        - {id: storefront, label: storefront}
        - {id: inventory, label: inventory}
        - {id: payments, label: payments}
        - {id: provider, label: api.payments.example}
      answer: [inventory, payments]
      explanation: "checkout reserves stock in inventory and charges payments. `api.payments.example` only shows up in traces: the payments provider call is a span, not an instrumented HTTP request."
      hint: "Try `sum by (server_address) (rate(http_client_request_duration_seconds_count{service_name=\"checkout\"}[5m]))`."
    - id: codes
      prompt: "Which status codes does the payments `/charge` route return during normal traffic?"
      multiple: true
      options:
        - {id: "200", label: "200"}
        - {id: "402", label: "402"}
        - {id: "500", label: "500"}
        - {id: "503", label: "503"}
      answer: ["200", "402"]
      explanation: "200 for captured payments and 402 for the ~2% of cards the simulated issuer declines. 503 only appears when you inject a fault."
      hint: "Group the server request counter for payments by `http_response_status_code`."
    - id: env
      prompt: "Every series carries a `deployment_environment_name` label, set from the OpenTelemetry resource. What is its value?"
      input: text
      answer: lab
      explanation: "The shop sets `OTEL_RESOURCE_ATTRIBUTES=deployment.environment.name=lab,...`. Resource attributes become labels on every metric the process sends, which is how you'd tell staging from production."
      hint: "Run `count by (deployment_environment_name) (inventory_stock)`, or use the label browser."
hints:
  - 'Explore has a **Builder** mode (pick metrics and label filters from drop-downs) and a **Code** mode (type MetricsQL with autocomplete). Toggle between them at the top right of the query editor.'
  - 'In Builder mode, label drop-downs only list values that actually exist for the selected metric — no guessing required.'
  - 'In Code mode, `count by (label_name) (metric_name)` switched to **Table** view gives an instant list of every distinct value of that label.'
---

Before you write a query on an unfamiliar service — or when you're five minutes into an incident — you rarely know the exact metric or label names off the top of your head. Is it `status`, `code`, or `http_response_status_code`? Which services even emit that metric?

**Grafana Explore** is built for this discovery loop: a disposable scratchpad with one query, one view, and no dashboard to save.

## Navigating Explore

Open **Grafana Explore** using the link below (VictoriaMetrics is already selected as the data source):

| Feature | When to use it |
| --- | --- |
| **Builder** mode | Pick a metric from the **Metrics browser** and open label drop-downs to see every label key and value that actually exists in the time range. |
| **Code** mode | Write MetricsQL directly with autocomplete for metric and label names. Press **Shift + Enter** to run. |
| **Table** view | Switch from Graph to Table whenever you want to read exact label values without hovering over overlapping lines. |
| **Split** | Open a second Explore pane side by side to compare two metrics or time windows. |

## Server vs. client HTTP metrics

OpenTelemetry instruments both sides of an HTTP call separately, which is how you map service dependencies from metrics alone:

```text
[caller: checkout]  ──outgoing──▶  [callee: inventory]
  emits: http_client_...             emits: http_server_...
    service_name="checkout"            service_name="inventory"
    server_address="inventory"         http_route="/reserve"
```

- **`http_server_*`**: incoming requests *handled by* `service_name`. Every HTTP service has these.
- **`http_client_*`**: outgoing HTTP requests *made by* `service_name`, with `server_address` identifying who it called. Leaf services that don't call other HTTP services won't appear here at all.

### Common traps

- **Confusing `service_name` and `server_address` on client metrics.** `service_name` is always the *caller* (who emitted the metric); `server_address` is the *callee* (the target host).
- **Reading labels off a crowded graph legend.** If you just want the unique values of a label, run `count by (label_name) (metric{...})` and switch to **Table** view.

> [!TIP]
> Once an Explore query looks useful, click **Add → Add to dashboard** to turn it directly into a panel. It's often the fastest way to start a real dashboard.

## Try it

Open **Grafana Explore** below and inspect the shop's live metrics to answer the four questions.

### What to look for

Every answer is directly observable in the label drop-downs (Builder mode) or in a `count by (...)` table (Code mode) — verify each one against the live data rather than guessing.
