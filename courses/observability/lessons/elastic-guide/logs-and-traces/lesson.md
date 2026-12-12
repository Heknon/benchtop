---
title: From a log line to its trace
summary: Start from an error log in Discover, follow its trace.id to the full trace, and find what really went wrong.
kind: quiz
minutes: 8
concepts: [log correlation, trace.id, Discover, KQL]
assumes: [Reading a trace waterfall]
sources:
  - "backends/elastic/plugin.yaml"
  - "backends/elastic/collector.yaml"
tools: ["elastic:discover", "elastic:apm"]
quiz:
  questions:
    - id: storefront-log
      prompt: "In `logs-apm*`, find an **error** log from **storefront**. What does it say?"
      options:
        - {id: checkout, label: "checkout failed for user user-…: HTTP 502"}
        - {id: stock, label: "order …: stock reservation failed"}
        - {id: placed, label: "order … placed: … item(s)"}
        - {id: timeout, label: "connection timed out"}
      answer: checkout
      explanation: "storefront logs this whenever checkout returns an error. It tells you *that* checkout failed, not why."
      hint: "KQL: `service.name : \"storefront\" and log.level : (ERROR or error)`. Python writes the level in capitals; KQL on keyword fields is case-sensitive."
    - id: who-logged
      prompt: "Pick a storefront error whose trace also contains a `payment declined` line, and filter Discover on its `trace.id`. Which services wrote a log line in that trace?"
      multiple: true
      options:
        - {id: storefront, label: storefront}
        - {id: checkout, label: checkout}
        - {id: inventory, label: inventory}
        - {id: payments, label: payments}
      answer: [storefront, checkout, payments]
      explanation: "payments warns that the payment was declined, checkout logs `payment failed`, storefront logs `checkout failed`. Read bottom-up, the logs tell the story in order."
      hint: "Click the `trace.id` value in the document and choose **Filter for value**."
    - id: root
      prompt: "Open the trace in APM. On which span is the root-cause exception recorded?"
      options:
        - {id: authorize, label: "provider.authorize (payments)"}
        - {id: charge, label: "POST /charge (payments)"}
        - {id: checkout, label: "POST /checkout (checkout)"}
        - {id: api, label: "POST /api/checkout (storefront)"}
      answer: authorize
      explanation: "`provider.authorize` records a `CardDeclined` exception and sets its status to ERROR. Everything above it is a consequence. (A declined card is a 402 on `POST /charge`, which Elastic doesn't count as a server failure.)"
      hint: In the waterfall, look for the span with an error marker deepest in the tree.
hints:
  - "Open **Discover**, select the `logs-apm*` data view, and set the time picker to the last 15 minutes."
  - "Filter with KQL on `service.name` and `log.level`—remember keyword fields are case-sensitive, so try `log.level : (ERROR or error)`."
  - "Once you find a failure log, click its `trace.id` and choose **Filter for value** to see every service's logs for that request, then open the same `trace.id` in APM."
---

Most real incidents don't start on a tidy APM dashboard—they start when someone pastes a single error log line into chat. On its own, an edge service's error line rarely explains the root cause; it just says a downstream call failed. What turns that dead end into the full story is its **`trace.id`**.

## How logs and traces connect

Every log line emitted inside a handled request is automatically stamped with the active `trace.id` and `span.id`. Even though logs are indexed into `logs-apm*` and spans into `traces-apm*`, that shared `trace.id` lets you pivot cleanly in either direction:

```text
Discover (logs-apm*)                        Kibana APM (traces-apm*)
┌───────────────────────────────────┐       ┌──────────────────────────────────┐
│ @timestamp  service   message     │       │ Trace waterfall                  │
│ 10:01:02    gateway   HTTP 502    │──┐    │ [gateway] POST /order   (502)    │
│             trace.id: 4bf92f35... │──┼───►│  └─ [billing] POST /pay (402)    │
│ 10:01:02    billing   declined    │◄─┘    │      └─ bank.charge     [ERROR]  │
└───────────────────────────────────┘       └──────────────────────────────────┘
                shared correlation key: trace.id
```

- **Log → Trace**: filter Discover on `trace.id` to see every service's log lines for that single request in chronological order, then paste the `trace.id` into APM's trace search to inspect the waterfall and recorded exceptions.
- **Trace → Logs**: from any transaction in Kibana APM, click its **Logs** tab to pull every correlated log line without leaving the waterfall.

## Filtering logs in Discover with KQL

In Discover, use Kibana Query Language (KQL) in the search bar to narrow down noisy streams—for example:

```text
service.name : "gateway" and log.level : (ERROR or error)
```

> [!WARNING]
> **KQL is case-sensitive on keyword fields.** Different runtimes log levels as `ERROR`, `error`, or `WARN`. If `log.level : "error"` returns zero hits, check the field values in the left sidebar or match both cases with `(ERROR or error)`.

Also keep in mind how HTTP 4xx errors behave across services: a downstream service returning a 4xx (like `402 Payment Required`) may not mark its own server transaction as a failure, yet it still records an exception on its child span and causes upstream callers to log errors and return `502`.

> [!TIP]
> In Discover, hover over `service.name`, `log.level`, and `message` in the left field list and click **+** to add them as table columns. Reading a compact table is much faster than expanding raw JSON documents.

## Try it

No fault injection is needed here—roughly 2% of card payments are declined in normal shop traffic, leaving a clean trail of logs and spans across services.

Open **Discover** below, switch to `logs-apm*`, and find an error log from **storefront**. Filter on its `trace.id` to see the whole cross-service log trail, then open that trace in **Kibana APM**.

**What to look for:**
- The exact error message **storefront** logs when a checkout fails.
- Every service that emitted a log line for a declined-payment `trace.id`.
- The deepest span in the APM waterfall that holds the recorded exception.

