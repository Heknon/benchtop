---
title: All logs for a trace
summary: Use trace_id to pull every line one request wrote across services, then do it for every failed checkout at once with
  a subquery.
kind: query
minutes: 8
concepts: [trace_id, log correlation, in() subquery, fields]
assumes: [LogsQL field filters, Correlating logs with traces]
sources:
  - "backends/victorialogs/plugin.yaml"
  - "backends/victorialogs/collector.yaml"
query:
  backend: victorialogs
  language: logsql
  range_s: 900
  examples:
  - {label: 'Step 1: recent checkout errors', query: '_time:15m service.name:=checkout severity_text:=ERROR | sort by (_time
      desc) | limit 5 | fields _time, trace_id, _msg'}
  - {label: 'Step 2: one trace (paste an id)', query: '_time:15m trace_id:="paste-a-trace-id" | sort by (_time) | fields _time,
      service.name, severity_text, _msg'}
checks:
- id: shape
  type: query
  title: Filter on `trace_id` with an `in(...)` subquery
  must_include: [trace_id, in(]
  expect:
    rows: {min: 1}
    columns: [_time, service.name, _msg]
  success: The subquery finds the traces, the outer query their logs.
  must_match:
  - {pattern: 'in\([^)]*service\.name\s*:=?\s*checkout', message: 'Find the traces where checkout itself logged an error:
      filter the subquery on `service.name:=checkout`.'}
- {id: answer, type: query, title: Every line from the traces in which checkout logged an ERROR, reference: '_time:15m trace_id:in(_time:15m
    service.name:=checkout severity_text:=ERROR | fields trace_id)', hint: 'Inside `in(...)`, write the query that finds checkout''s
    ERROR lines and end it with `| fields trace_id`. Put `_time:15m` on both the inner and the outer query, and return whole
    log entries.', success: 'Every failed checkout tells the same story: checkout reserves stock, payments declines the card,
    checkout gets a 402 and logs `payment failed`, storefront gets a 502 and logs `checkout failed`. Six lines, three services,
    one trace_id.'}
hints:
- 'Start by running the starter query to inspect checkout''s ERROR lines and grab a `trace_id`, or jump directly to an `in(...)` subquery on `trace_id`.'
- 'The inner query must end with `| fields trace_id` so it produces a single-column list of trace IDs where `service.name:=checkout` logged `severity_text:=ERROR`.'
- 'Wrap that inner query inside `_time:15m trace_id:in(...)` with `_time:15m` on both the inner and outer queries, and omit any outer `| fields` pipe so whole log entries are returned.'
---

A single failing checkout crosses three services (`storefront` → `checkout` → `payments`), and each writes its own logs. Filtering to `service.name:=checkout` only shows *checkout's* side of the failure—you miss why `payments` declined the card and what `storefront` sent back to the user.

Because OpenTelemetry attaches the active span's **`trace_id`** and **`span_id`** to every log record written inside it, every line emitted anywhere in the call chain shares the exact same `trace_id`.

## Two-step correlation vs. one subquery

When debugging a single request interactively, you usually work in two steps:
1. Query for a failing log line and copy its `trace_id`.
2. Query `_time:15m trace_id:="<id>" | sort by (_time)` to read the whole request chronologically across all services.

When you want *every* failing request's cross-service logs at once, LogsQL's **`in(...)` subquery** collapses both steps into one query:

```text
Inner query:  find target log lines ──▶ | fields trace_id ──▶ [id_1, id_2, ...]
                                                                      │
Outer query:  _time:15m trace_id:in( ─────────────────────────────────┘ )
              ──▶ returns ALL lines from ALL services for those traces
```

Here is a parallel example that pulls every log line across all services for every trace where `payments` logged a `WARN`:

```logsql
_time:15m trace_id:in(
  _time:15m service.name:=payments severity_text:=WARN | fields trace_id
)
```

`field:in(<query> | fields <col>)` matches any entry whose `field` equals any value returned by the subquery. The same pattern works for any shared identifier—`trace_id`, `user.id`, `order.id`, or `host.name`.

## Common traps

> [!WARNING]
> **Three things that break `in(...)` subqueries:**
> 1. **Forgetting `| fields trace_id`** inside `in(...)` — the subquery must emit a single field, or VictoriaLogs won't know which column to match.
> 2. **Forgetting `_time:` on the outer query** — the inner `_time:15m` only scopes the subquery; without `_time:15m` on the outer query, VictoriaLogs scans all stored history for those IDs.
> 3. **Adding `| fields ...` to the outer query** when you need whole log records — that strips away the rest of the columns.

> [!TIP]
> Once you have a `trace_id`, you can paste it straight into your trace backend (such as Jaeger) to inspect the exact spans and timings around those log lines.

## Try it

Return **every log entry** (all fields, no trailing `fields` pipe on the outer query) from the **last 15 minutes** that belongs to a trace in which **checkout** logged an **ERROR**.

**What to look for:** rows from multiple services (`storefront`, `checkout`, `payments`) sharing the same `trace_id`. Pick one `trace_id` and read its lines in time order: `checkout` reserves stock, `payments` declines the card, `checkout` logs `payment failed`, and `storefront` logs `HTTP 502`.

