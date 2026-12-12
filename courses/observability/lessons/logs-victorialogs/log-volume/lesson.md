---
title: Log volume over time
summary: Bucket logs by time with stats by (_time:1m) to graph how many lines each service writes.
kind: query
minutes: 6
concepts: [time buckets, log volume, stats by _time]
assumes: [LogsQL stats by]
sources:
  - "backends/victorialogs/plugin.yaml"
  - "backends/victorialogs/collector.yaml"
query:
  backend: victorialogs
  language: logsql
  range_s: 900
  examples:
    - {label: All logs per minute, query: "_time:15m | stats by (_time:1m) count() logs"}
    - {label: Per service, every 30s, query: "_time:15m | stats by (_time:30s, service.name) count() logs"}
checks:
  - id: shape
    type: query
    title: "Bucket with `stats by (_time:1m, ...)`"
    must_include: ["_time:1m", "stats"]
    expect: {rows: {min: 2}, columns: [_time, logs]}
    success: One row per minute; the lab draws it as a graph.
  - id: answer
    type: query
    title: "Lines that aren't httpx chatter, per minute and service"
    reference: '_time:15m -scope.name:=httpx | stats by (_time:1m, service.name) count() logs'
    value_columns: [logs]
    tolerance: 0.05
    hint: "Exclude the httpx logger with `-scope.name:=httpx`, then `| stats by (_time:1m, service.name) count() logs`."
    success: "checkout's line is the order rate: one `order ... placed` per successful checkout. The others only log when something goes wrong."
hints:
  - "Keep `_time:15m` as the window filter before `|`, and add a negated field filter on `scope.name` to drop HTTP client chatter."
  - "The Python HTTP client logs under `scope.name:=httpx`; exclude it with `-scope.name:=httpx`."
  - "Bucket by 1-minute intervals AND service in `stats`: `stats by (_time:1m, service.name) count() logs`."
---

A 15-minute total tells you *which* service logged the most, but not *when* it started. During an incident, the first question is almost always *"did this start after the 14:20 deploy, or has it been steady all day?"*

Adding a time bucket to `stats by (...)` turns a flat count into a time-series chart of log volume over time.

## Time buckets in `stats`

Putting `_time:<step>` inside `by (...)` floors every log entry's timestamp to the start of its bucket (any duration works: `10s`, `30s`, `1m`, `5m`, `1h`). Add another field alongside `_time:<step>` to split the chart into one series per value:

```text
raw logs (_time:15m) ──▶ | stats by (_time:30s, severity_text) count() lines
                            ├── 10:00:00  INFO   118
                            ├── 10:00:00  ERROR    2
                            ├── 10:00:30  INFO   121
                            └── ...  ──▶ one charted line per severity_text
```

Here is a parallel example graphing log volume every 30 seconds by severity, excluding the load generator:

```logsql
_time:15m -service.name:=loadgen
| stats by (_time:30s, severity_text) count() lines
```

Whenever a query returns a `_time` column alongside numeric columns, the lab renders it as a line chart—one line per distinct combination of the remaining `by` fields. Click **Table** to inspect the underlying bucketed rows.

## Cutting out instrumentation noise

HTTP client libraries like `httpx` log an `INFO` line on every single outbound request (`HTTP Request: POST http://...`). That chatter easily dwarfs your application's own logs and flattens real signal on a chart. Because the logger name is stored in `scope.name`, a single negated field filter strips it out before bucketing.

## Common traps

> [!WARNING]
> **Two `_time:` clauses, two different jobs:** `_time:15m` *before* `|` sets the **search window** (how far back to scan); `_time:1m` *inside* `stats by (...)` sets the **bucket size** (chart resolution). Leaving out the first scans all history; leaving out the second collapses the whole window into one point.

> [!NOTE]
> The rightmost (newest) bucket is still open and collecting logs, so it almost always dips lower than earlier full minutes. Don't mistake a partial minute for a sudden traffic drop.

## Try it

Exclude the `httpx` logger's chatter and chart the remaining log lines per **minute** and **service** over the last **15 minutes**, naming the count column `logs`.

**What to look for:** a multi-line chart where `checkout` forms a steady top line (roughly one `order ... placed` line per successful order) while `payments` and `storefront` hover near zero except when declines or errors occur. Switch to **Table** to see the per-minute rows.

