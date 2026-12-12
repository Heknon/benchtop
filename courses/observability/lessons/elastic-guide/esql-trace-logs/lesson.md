---
title: All logs for one trace
summary: Find a failed trace with ES|QL, then pull every log line written during it.
kind: query
manual_solution: true
minutes: 7
concepts: [trace.id, logs-apm, log correlation, KEEP]
assumes: [ES|QL FROM, WHERE and STATS]
sources:
  - "backends/elastic/plugin.yaml"
  - "backends/elastic/collector.yaml"
query:
  backend: elastic
  language: esql
  range_s: 900
  examples:
    - {label: "Step 1: recent failed checkouts", query: "FROM traces-apm* | WHERE processor.event == \"transaction\" AND transaction.name == \"POST /api/checkout\" AND event.outcome == \"failure\" | SORT @timestamp DESC | KEEP @timestamp, trace.id, http.response.status_code | LIMIT 5"}
    - {label: Recent error logs, query: "FROM logs-apm* | WHERE TO_LOWER(log.level) == \"error\" | SORT @timestamp DESC | KEEP @timestamp, service.name, message, trace.id | LIMIT 20"}
checks:
  - id: shape
    type: query
    title: "Query `logs-apm*` filtered on one `trace.id`"
    must_include: ["logs-apm", "trace.id"]
    expect: {rows: {min: 1, max: 30}, columns: [service.name, message]}
    hint: Paste a trace id from step 1 into `WHERE trace.id == "..."`, and `KEEP` at least `service.name` and `message`.
    success: "One request's story, told by every service it passed through. Expect lines from payments, checkout and storefront."
hints:
  - "Run the first query example (**Step 1: recent failed checkouts**) to get a list of failed `POST /api/checkout` transactions and copy one `trace.id`."
  - "Switch back to the starter query on `logs-apm*`, paste that id inside `WHERE trace.id == \"...\"`, sort chronologically (`SORT @timestamp`), and `KEEP` at least `service.name` and `message`."
  - "Getting zero rows? Logs can arrive a few seconds after spans—pick a `trace.id` from Step 1 that is at least 30 seconds old."
---

In the last three lessons you zoomed out—counting transactions, measuring p95 latency, and computing failure rates. ES|QL is equally sharp when you zoom all the way in: pulling every log line emitted during **one specific failing request** across every service it touched.

## Correlating two indices with `trace.id`

Spans and transactions live in `traces-apm*`, while application logs (and APM error documents) live in `logs-apm*`. Because every log written inside an instrumented request is stamped with the active `trace.id`, you can jump from a bad trace to its complete cross-service log trail in two quick queries:

```text
Query 1: traces-apm*                         Query 2: logs-apm*
┌──────────────────────────────────┐         ┌──────────────────────────────────┐
│ Filter to problem transactions   │         │ WHERE trace.id == "<picked-id>"  │
│ SORT @timestamp DESC | LIMIT 5   │────────►│ SORT @timestamp                  │
│ KEEP @timestamp, trace.id, ...   │ trace.id│ KEEP @timestamp, service.name,   │
└──────────────────────────────────┘         │      log.level, message          │
                                             └──────────────────────────────────┘
```

Here is a parallel example that finds a **slow** `GET /api/products` request and then reads its logs in order:

```esql
// Step 1: grab a trace.id from traces-apm*
FROM traces-apm*
| WHERE processor.event == "transaction"
    AND transaction.name == "GET /api/products"
    AND transaction.duration.us > 80000
| SORT @timestamp DESC
| KEEP @timestamp, trace.id, transaction.duration.us
| LIMIT 5
```

```esql
// Step 2: pull every log line for that trace.id from logs-apm*
FROM logs-apm*
| WHERE trace.id == "<paste trace.id from step 1>"
| SORT @timestamp
| KEEP @timestamp, service.name, log.level, message
```

Notice the sort direction flips between the two steps: Step 1 sorts `DESC` to surface the most recent incidents, while Step 2 sorts ascending (`SORT @timestamp`) so you read the request's story chronologically from start to finish.

> [!NOTE]
> `logs-apm*` also contains APM **error** documents (recorded exceptions) sharing the same `trace.id`. Don't be surprised if one row has an empty `message`—its exception text lives in `error.exception.message`.

> [!WARNING]
> **Watch for ingestion lag:** Log pipelines can trail trace ingestion by a few seconds. If you copy a `trace.id` that is only 2 seconds old and `logs-apm*` returns zero rows, pick a trace from 30–60 seconds ago instead.

## Try it

About 2% of checkouts fail in normal traffic due to card declines, so there are always real failures to inspect.

1. Run the first example (**Step 1: recent failed checkouts**) and copy one `trace.id`.
2. Paste it into the starter query on `logs-apm*` and run it, returning at least `service.name` and `message`.

**What to look for:**
- A chronological trail of log lines across `payments`, `checkout`, and `storefront` telling the exact story of the declined checkout.
- Notice how the earliest warning comes from `payments` before `checkout` and `storefront` log their upstream `502` errors.

