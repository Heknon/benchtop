---
title: Latency with ES|QL
summary: Compute average and p95 latency per transaction name, and convert microseconds to milliseconds.
kind: query
minutes: 7
concepts: [AVG, PERCENTILE, EVAL, transaction.duration.us]
assumes: [ES|QL FROM, WHERE and STATS]
sources:
  - "backends/elastic/plugin.yaml"
  - "backends/elastic/collector.yaml"
query:
  backend: elastic
  language: esql
  range_s: 900
  examples:
    - {label: Slowest transactions right now, query: "FROM traces-apm* | WHERE processor.event == \"transaction\" | SORT transaction.duration.us DESC | KEEP @timestamp, service.name, transaction.name, transaction.duration.us | LIMIT 10"}
    - {label: Span latency by span name (payments), query: "FROM traces-apm* | WHERE processor.event == \"span\" AND service.name == \"payments\" AND @timestamp > NOW() - 15 minutes | STATS p95_us = PERCENTILE(span.duration.us, 95) BY span.name"}
checks:
  - id: shape
    type: query
    title: "Use `PERCENTILE(transaction.duration.us, 95)` grouped by `transaction.name`"
    must_include: ["PERCENTILE", "transaction.duration.us", "transaction.name", "storefront"]
    expect: {rows: {min: 2}, columns: [avg_ms, p95_ms, transaction.name]}
    success: "avg_ms and p95_ms per storefront transaction group. `POST /api/checkout` should be the slower one."
hints:
  - "Durations are stored in **microseconds** (`transaction.duration.us`). Start from the starter query and add a `PERCENTILE(transaction.duration.us, 95)` aggregation inside `STATS`."
  - "Aggregate first, then convert to milliseconds in `EVAL` by dividing by `1000.0` (not integer `1000`): `EVAL avg_ms = ROUND(avg_us / 1000.0, 1), p95_ms = ROUND(p95_us / 1000.0, 1)`."
  - "Use `KEEP transaction.name, avg_ms, p95_ms` to drop the intermediate `_us` columns and `SORT p95_ms DESC` to put the slowest endpoint on top."
---

Averages lie about latency. If 95% of requests finish in 20 ms and 5% stall for 1.5 seconds, the average looks a calm 94 ms—while 1 in 20 users is staring at a frozen screen. That is why real latency queries pair an average with a tail percentile like **p95** or **p99**.

## Aggregating and converting in two stages

Every transaction in `traces-apm*` stores its duration in `transaction.duration.us` (and child spans use `span.duration.us`), measured in **microseconds**. The cleanest ES|QL pattern aggregates raw microseconds first, then converts units once per summary row:

```text
raw transactions (duration in µs: 42310, 158400, ...)
  │ STATS ... BY transaction.name   ──► 1 row per endpoint (still in µs)
  │ EVAL ... / 1000.0               ──► convert summary rows to ms
  │ KEEP transaction.name, ...      ──► drop intermediate _us columns
  │ SORT ... DESC                   ──► slowest endpoints first
```

Here is a parallel example computing **median (p50)** and **p99** latency for the `checkout` service:

```esql
FROM traces-apm*
| WHERE processor.event == "transaction"
    AND service.name == "checkout"
    AND @timestamp > NOW() - 15 minutes
| STATS med_us = MEDIAN(transaction.duration.us),
        p99_us = PERCENTILE(transaction.duration.us, 99)
    BY transaction.name
| EVAL med_ms = ROUND(med_us / 1000.0, 1),
       p99_ms = ROUND(p99_us / 1000.0, 1)
| KEEP transaction.name, med_ms, p99_ms
| SORT p99_ms DESC
```

Common `STATS` aggregations you will reuse across dashboards and ad-hoc debugging:

| Function | What it computes |
| --- | --- |
| `AVG(field)` | Arithmetic mean across all rows in the group |
| `MEDIAN(field)` | 50th percentile (typical request, immune to extreme outliers) |
| `PERCENTILE(field, p)` | Tail latency—e.g. `95` for p95, `99` for p99 |
| `MIN(field)` / `MAX(field)` | Fastest and slowest single request in the window |

> [!WARNING]
> **Watch the units and division:** `transaction.duration.us` is in **microseconds** (`1 ms = 1000 µs`). Always divide by `1000.0` (floating point), not `1000`, so ES|QL never performs truncating integer division. And aggregate *before* `EVAL` so you convert a handful of summary rows instead of every raw document.

> [!TIP]
> Comparing `avg_ms` against `p95_ms` tells you how skewed an endpoint's latency is. When p95 is close to the average, latency is consistent; when p95 is 3–5× higher, you have a tail-latency bottleneck or intermittent dependency stall.

## Try it

For **storefront**, over the **last 15 minutes**, write an ES|QL query that returns one row per `transaction.name` with `avg_ms` (average) and `p95_ms` (95th percentile), both in milliseconds.

**What to look for:**
- Two storefront transaction groups: `POST /api/checkout` and `GET /api/products`.
- `POST /api/checkout` should have noticeably higher `avg_ms` and `p95_ms` than `GET /api/products` because it fans out through `checkout`, `inventory`, and `payments`.

