---
title: A Kibana dashboard for the shop
summary: Build a "Shop health" dashboard from ES|QL panels in Kibana.
kind: task
minutes: 12
concepts: [Kibana dashboard, ES|QL visualization, Lens]
assumes: [ES|QL STATS and EVAL]
sources:
  - "backends/elastic/plugin.yaml"
  - "backends/elastic/collector.yaml"
tools: ["elastic:esql", "elastic:discover"]
checks:
  - id: dashboard
    type: backend
    backend: elastic
    verify: kibana_dashboard
    title: A saved Kibana dashboard titled “Shop health”
    title_contains: Shop health
hints:
  - "In Kibana, go to **Dashboards → Create dashboard**, set the time picker to the last 15 minutes, and click **Add panel → ES|QL**."
  - "Paste each query, pick a chart type (line/bar/table), and click **Apply**—note that you don't need `@timestamp > NOW() - 15 minutes` because Kibana's time picker filters ES|QL panels automatically."
  - "Click **Save** on the dashboard itself (top right) and include `Shop health` in the title—saving only a panel won't satisfy the check."
---

Ad-hoc ES|QL queries are great when you are actively debugging, but nobody wants to re-type three queries every time they check if the shop is healthy. A **Kibana dashboard** turns those queries into live, auto-refreshing panels you can scan in five seconds.

## The RED health layout

A solid service health dashboard starts with the **RED** signals—**Rate**, **Errors**, and **Duration**—put side by side under one shared time picker:

```text
Dashboard: "Shop health"   [Time: Last 15m | Auto-refresh: 10s]
┌──────────────────────┐ ┌──────────────────────┐ ┌──────────────────────┐
│ 1. Rate (tpm)        │ │ 2. Duration (p95 ms) │ │ 3. Errors (rate)     │
│ BUCKET(@timestamp,   │ │ PERCENTILE(..., 95)  │ │ AVG(CASE(outcome ==  │
│   1 minute)          │ │ / 1000.0             │ │   "failure", 1, 0))  │
└──────────────────────┘ └──────────────────────┘ └──────────────────────┘
```

Two details change when moving ES|QL from the lab runner into a Kibana dashboard:
- **Drop the hardcoded time filter**: Kibana automatically injects the dashboard's time picker range into every ES|QL panel. If you leave `@timestamp > NOW() - 15 minutes` inside the query, zooming the dashboard out to 24 hours won't work.
- **Time bucketing with `BUCKET()`**: For time-series charts, `BUCKET(@timestamp, 1 minute)` slices timestamps into 1-minute buckets so Kibana can plot throughput over time.

## Build the dashboard

1. Open Kibana → **Dashboards → Create dashboard**. Set the time picker to **Last 15 minutes** and turn on auto-refresh (every **10 seconds**).
2. Add three panels via **Add panel → ES|QL**, pick a chart type for each, and click **Apply**:

**Panel 1 — Rate: transactions per minute by service** (line or bar chart):

```esql
FROM traces-apm*
| WHERE processor.event == "transaction"
| STATS transactions = COUNT(*) BY minute = BUCKET(@timestamp, 1 minute), service.name
```

**Panel 2 — Duration: p95 latency per service in ms** (bar chart):

```esql
FROM traces-apm*
| WHERE processor.event == "transaction"
| STATS p95_us = PERCENTILE(transaction.duration.us, 95) BY service.name
| EVAL p95_ms = ROUND(p95_us / 1000.0, 1)
| KEEP service.name, p95_ms
```

**Panel 3 — Errors: failure rate per service** (bar chart or table):

```esql
FROM traces-apm*
| WHERE processor.event == "transaction"
| EVAL failed = CASE(event.outcome == "failure", 1, 0)
| STATS failure_rate = AVG(failed) BY service.name
```

3. Click **Save** (top right) and title the dashboard **Shop health** (a suffix like `Shop health (mine)` is fine).

> [!TIP]
> Prefer drag-and-drop over writing queries? **Create visualization** opens **Lens**, where you drag fields from a data view. ES|QL and Lens panels work side by side on the same dashboard.

> [!NOTE]
> The APM app already provides curated per-service screens. Custom dashboards earn their keep when they combine views APM keeps separate: multiple services side by side, log error counts, or business metrics like order volume.

## Try it

Build and save your **Shop health** dashboard in Kibana, then press **Check** here.

**What to look for:**
- All three RED panels rendering live data that updates every 10 seconds.
- Try changing the dashboard time picker (e.g. to **Last 1 hour**)—every panel should smoothly re-query without editing any ES|QL.

