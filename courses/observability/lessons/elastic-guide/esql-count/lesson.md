---
title: Counting with ES|QL
summary: "Write your first ES|QL pipeline: count transactions per service in the last 15 minutes."
kind: query
minutes: 6
concepts: [ES|QL, FROM, WHERE, STATS ... BY, SORT, processor.event]
assumes: [Kibana APM transactions]
sources:
  - "backends/elastic/plugin.yaml"
  - "backends/elastic/collector.yaml"
query:
  backend: elastic
  language: esql
  range_s: 900
  examples:
    - {label: Ten raw transaction documents, query: "FROM traces-apm* | WHERE processor.event == \"transaction\" | KEEP @timestamp, service.name, transaction.name, transaction.duration.us | LIMIT 10"}
    - {label: Spans vs transactions, query: "FROM traces-apm* | STATS docs = COUNT(*) BY processor.event"}
    - {label: Transactions per minute, query: "FROM traces-apm* | WHERE processor.event == \"transaction\" AND @timestamp > NOW() - 15 minutes | STATS transactions = COUNT(*) BY minute = BUCKET(@timestamp, 1 minute) | SORT minute"}
checks:
  - id: shape
    type: query
    title: "Filter to transactions and use `STATS ... BY service.name`"
    must_include: ["traces-apm", "processor.event", "STATS", "service.name"]
    expect: {rows: {min: 2}, columns: [transactions, service.name]}
    success: One row per service, with a `transactions` column.
  - id: answer
    type: query
    title: Transactions per service in the last 15 minutes
    reference: 'FROM traces-apm* | WHERE processor.event == "transaction" AND @timestamp > NOW() - 15 minutes | STATS transactions = COUNT(*) BY service.name'
    value_columns: [transactions]
    tolerance: 0.05
    hint: "Keep only `processor.event == \"transaction\"` and the last 15 minutes (`@timestamp > NOW() - 15 minutes`), then `STATS transactions = COUNT(*) BY service.name`."
    success: storefront and inventory handle about twice as many requests as checkout and payments.
hints:
  - "ES|QL is a pipeline (`FROM ... | WHERE ... | STATS ... | SORT ...`). Check the starter query: it already filters the time window, so you need to narrow `processor.event` and change the grouping."
  - "Combine two conditions in `WHERE` with `AND`: keep only `processor.event == \"transaction\"` alongside `@timestamp > NOW() - 15 minutes`."
  - "Group by `service.name` and name the aggregated column `transactions`: `STATS transactions = COUNT(*) BY service.name`, then sort descending."
---

Kibana's APM screens are great for standard views, but the moment you want a custom slice—comparing volume across services, grouping by a custom label, or building a cross-signal panel—you reach for **ES|QL** (Elasticsearch Query Language).

## The ES|QL pipeline mental model

Unlike SQL, where clauses jump around in execution order, ES|QL reads top to bottom as a table pipeline. Each `|` passes the current table into the next command:

```text
FROM traces-apm*        ──► raw documents (transactions + spans mixed together)
  │ WHERE ...           ──► filter rows by field values and time window
  │ STATS ... BY ...    ──► collapse rows into 1 summary row per group
  │ SORT ... DESC       ──► order the summary table
  │ LIMIT ...           ──► keep only the top N rows
```

Here is a parallel example that counts **spans** by `span.type` over the last 10 minutes:

```esql
FROM traces-apm*
| WHERE processor.event == "span" AND @timestamp > NOW() - 10 minutes
| STATS spans = COUNT(*) BY span.type
| SORT spans DESC
```

Notice the syntax details that trip people up at first:
- **`==` vs `=`**: use `==` for equality tests in `WHERE`, and single `=` to name a computed column in `STATS` or `EVAL`.
- **Double quotes**: string literals like `"span"` or `"transaction"` use double quotes.
- **`KEEP` and `LIMIT`**: handy when inspecting raw rows so you don't drown in 80+ APM columns.

## Common trap: transactions and spans share one index

APM Server writes both transactions *and* child spans into `traces-apm*`. They are separated by a single field: `processor.event`, which is either `"transaction"` or `"span"`.

If you omit `processor.event == "transaction"`, your count includes every outgoing HTTP call, database query, and internal framework span—easily inflating request counts by 5–10×. Run the starter query first to see how many span documents exist compared to transactions.

> [!WARNING]
> **Explicit time window required:** The lab executes your ES|QL query directly against Elasticsearch without Kibana's UI time picker. Always include `@timestamp > NOW() - 15 minutes` in your `WHERE` clause (in Kibana's ES|QL editor, the time picker injects that filter for you).

## Try it

Modify the starter query to count **transactions** per `service.name` over the **last 15 minutes**, naming the count column `transactions` (and sorting highest first so it's easy to read).

**What to look for:**
- One row per instrumented service (`storefront`, `inventory`, `checkout`, `payments`, and possibly `loadgen`).
- `storefront` and `inventory` should show roughly **twice** as many transactions as `checkout` and `payments`, because product browsing hits `storefront` and `inventory` without touching checkout or payments.

