---
title: Error ratio per service
summary: Count errors and totals in one stats pipe with count() if, then divide them with math.
kind: query
minutes: 7
concepts: [conditional stats, count() if, math pipe, ratio]
assumes: [LogsQL stats by]
sources:
  - "backends/victorialogs/plugin.yaml"
  - "backends/victorialogs/collector.yaml"
query:
  backend: victorialogs
  language: logsql
  range_s: 900
  examples:
  - {label: Errors and totals per service, query: '_time:15m | stats by (service.name) count() if (severity_text:=ERROR) errors,
      count() total'}
  - {label: checkout's order failure ratio, query: '_time:15m scope.name:=shop.checkout | stats count() if (severity_text:=ERROR)
      failed, count() if (placed) placed | math failed / (failed + placed) as failure_ratio'}
checks:
- id: shape
  type: query
  title: Compute an `error_ratio` per service with `math`
  must_include: [count(), if, math, service.name]
  expect:
    rows: {min: 2}
    columns: [service.name, error_ratio]
  success: A ratio per service, between 0 and 1.
  mistakes:
  - {pattern: count\(\)\s*if\s*\(\s*-, message: 'Divide the errors by all log lines (`count()`), not only by the non-error
      ones.'}
  must_match:
  - {pattern: '_time:\s*(15m|900s)\b', message: 'The question asks about the last 15 minutes: start with `_time:15m`.'}
- id: answer
  type: query
  title: Share of each service's log lines at ERROR, last 15 minutes
  reference: _time:15m | stats by (service.name) count() if (severity_text:=ERROR) errors, count() total | math errors / total
    as error_ratio | fields service.name, error_ratio
  value_columns: [error_ratio]
  ignore_columns: [errors, total]
  expect:
    columns: [service.name, error_ratio]
  tolerance: 0.05
  hint: 'Count ERROR lines and all lines in the same `stats by (service.name)`, divide with `| math errors / total as error_ratio`,
    and end with `| fields service.name, error_ratio`. Don''t filter the lines before `stats`: the total needs all of them.'
  success: 'About 1% for checkout and storefront, 0 for the rest. The total includes every httpx line, so this is a share
    of log volume, not of requests: compare it over time, not with your SLO.'
hints:
- 'Keep `_time:15m` unfiltered before `| stats` so `total` counts every log line; use `count() if (severity_text:=ERROR)` for the numerator.'
- 'Pipe the aggregated rows into `| math errors / total as error_ratio` to compute the ratio per service.'
- 'Finish with `| fields service.name, error_ratio` to drop the intermediate `errors` and `total` columns.'
---

Raw error counts lie without a denominator. Twenty errors in 15 minutes is a full outage for a service that wrote 25 lines, and harmless background noise for one that wrote 200,000. Dividing errors by total volume lets you compare services of wildly different sizes—and compare the same service before and after a deploy.

## Conditional counts and `math` in one pass

To compute a ratio, you need **both** the subset count (errors) and the total count in the same row. That means you must let *all* log lines enter `stats`, then apply a filter *inside* `count() if (...)`:

```text
all logs (_time:15m) ──▶ | stats by (scope.name)
                             ├── count() if (severity_text:=WARN) ──▶ warns
                             └── count()                          ──▶ total
                         ──▶ | math warns / total as warn_ratio
                         ──▶ | fields scope.name, warn_ratio
```

Here is a parallel example computing each logger's **WARN** share over the last 15 minutes:

```logsql
_time:15m
| stats by (scope.name)
    count() if (severity_text:=WARN) warns,
    count() total
| math warns / total as warn_ratio
| fields scope.name, warn_ratio
```

- `count() if (<filter>) <alias>` counts only the entries in each group that match `<filter>`.
- `math <expr> as <alias>` evaluates row-wise arithmetic (`+`, `-`, `*`, `/`, `%`, plus functions like `round(x, 0.01)`, `abs`, `min`, `max`) and attaches the new column to each row.
- `fields ...` drops the intermediate numerator/denominator columns so the output table stays clean.

## Common traps

> [!WARNING]
> **Don't filter to `ERROR` before `| stats`!** If you write `_time:15m severity_text:=ERROR | stats ...`, only error lines reach `stats`—so `total` equals `errors` and every ratio becomes `1`. Also divide by `count()` (all lines), not `count() if (-severity_text:=ERROR)` (non-errors only).

> [!TIP]
> **Watch your denominator.** Because `httpx` writes an `INFO` line on every outbound HTTP call, dividing errors by *all* log lines measures error share of *log volume*, not true request failure rate. Compare it as a trend over time—or filter to a logger that writes once per request (like `scope.name:=shop.checkout` in the second example) when you want a true request failure ratio.

## Try it

The starter query already computes `errors` and `total` per `service.name` over the last 15 minutes. Extend it to calculate `error_ratio` (between 0 and 1) for each service and return **only** `service.name` and `error_ratio`.

**What to look for:** a compact two-column table with one row per service—roughly `0.01` (~1%) for `checkout` and `storefront`, and `0` for the other services.

