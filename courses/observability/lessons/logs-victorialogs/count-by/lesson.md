---
title: Counting with stats
summary: Pipe matching logs into stats to count them per service, per severity, or per any other field.
kind: query
minutes: 6
concepts: [pipes, stats, count, by, sort]
assumes: [LogsQL field filters]
sources:
  - "backends/victorialogs/plugin.yaml"
  - "backends/victorialogs/collector.yaml"
query:
  backend: victorialogs
  language: logsql
  range_s: 900
  examples:
  - {label: All lines in 15 minutes, query: '_time:15m | stats count() logs'}
  - {label: By severity, query: '_time:15m | stats by (severity_text) count() logs'}
  - {label: Busiest loggers, query: '_time:15m | stats by (service.name, scope.name) count() logs | sort by (logs desc)'}
checks:
- id: shape
  type: query
  title: Use `stats by (service.name)` with a column named `logs`
  must_include: [stats, service.name]
  expect:
    rows: {min: 2}
    columns: [service.name, logs]
  success: One row per service.
  mistakes:
  - {pattern: count_uniq, message: 'Count log lines with `count()`. `count_uniq(trace_id)` counts requests, which only matches
      while each one logs once.'}
  must_match:
  - {pattern: '_time:\s*(15m|900s)\b', message: 'The question asks about the last 15 minutes: start with `_time:15m`.'}
- id: answer
  type: query
  title: WARN and ERROR lines per service, last 15 minutes
  reference: _time:15m severity_text:in(WARN, ERROR) | stats by (service.name) count() logs
  value_columns: [logs]
  tolerance: 0.05
  hint: Filter first (`severity_text:in(WARN, ERROR)` or `severity_number:>=13`), then `| stats by (service.name) count()
    logs`. Group by `service.name` only.
  success: payments only warns (card declines); checkout and storefront log the errors that follow. inventory hardly logs
    at all in normal traffic.
hints:
- 'Everything before the first `|` filters raw log lines: start with `_time:15m` and keep only WARN and ERROR severities (`severity_text:in(WARN, ERROR)` or `severity_number:>=13`).'
- 'Pipe into `| stats by (service.name)` so you get one row per service (group by `service.name` only, not `severity_text`).'
- 'Count rows and name the column `logs` with `count() logs` (you can optionally append `| sort by (logs desc)` to order by busiest service).'
---

Reading individual log lines works when there are ten of them. When an alert fires and five services are logging thousands of lines a minute, scrolling through raw messages is a waste of time—you want a summary table first: *which service is shouting, and how loudly?*

LogsQL splits every query into two phases connected by **pipes (`|`)**:

```text
[ filters ]                |  [ stats by (...) ]          |  [ sort / limit ]
select matching log lines  ──▶ aggregate into summary rows ──▶ rank or trim results
```

Everything before the first `|` picks which log entries enter the pipeline. Each `|` stage transforms the output of the stage before it.

## Aggregating with `stats`

Here is a parallel example that counts how many lines each Python logger (`scope.name`) wrote in the last 15 minutes, sorted highest first:

```logsql
_time:15m
| stats by (scope.name) count() total
| sort by (total desc)
```

| Part | Meaning |
| --- | --- |
| `stats by (scope.name)` | collapse entries into one row per distinct `scope.name` |
| `count()` | count matching log entries in each group |
| `total` | alias for the output column (default without an alias is `count(*)`) |

You can group by multiple fields—`by (service.name, scope.name)`—and compute multiple metrics in one pass:

```logsql
_time:15m service.name:=storefront
| stats by (severity_text) count() lines, count_uniq(trace_id) traces
```

Other built-in `stats` functions include `sum`, `avg`, `min`, `max`, `quantile(0.95, field)`, and `count_uniq(field)`.

## Handy follow-up pipes

| Pipe | What it does |
| --- | --- |
| `sort by (total desc)` | order rows descending (`asc` is default) |
| `limit 10` | keep only the first 10 rows |
| `fields _time, _msg` | project only the listed columns |
| `field_names` | list every field seen in the matching logs, with counts |

## Common traps

> [!WARNING]
> **Filter *before* `stats`, not after.** Once `| stats by (service.name) count() logs` runs, the output rows only have two columns: `service.name` and `logs`. Fields like `severity_text` no longer exist downstream of `stats`.

> [!NOTE]
> Omitting `by (...)` collapses *all* matching logs into a single total row. Also watch `count()` vs. `count_uniq(trace_id)`: `count()` counts log lines, while `count_uniq(trace_id)` counts distinct requests.

## Try it

Count all **WARN and ERROR** log lines per **service** over the last **15 minutes**, naming the count column `logs`.

**What to look for:** one row per service (`service.name` and `logs` columns). Notice that `payments` logs warnings on card declines, `checkout` and `storefront` log the resulting errors, and `inventory` stays quiet under normal traffic.

