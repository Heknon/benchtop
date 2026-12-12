---
title: When scraping hurts
summary: Add 5,000 idle queues to the cluster and measure what the per-object endpoint costs to scrape.
kind: experiment
minutes: 10
concepts: [prometheus-endpoints, management-stats]
assumes: [Aggregated and per-object metrics]
sources:
- "deploy/victoriametrics/scrape.yaml"
- "metric:scrape_duration_seconds"
tools: [victoriametrics:explore]
experiment:
  hypothesis: Scraping `/metrics/per-object` stays as cheap with thousands of queues as with a handful.
  steady_state:
    backend: victoriametrics
    query: max(scrape_duration_seconds{job="rabbitmq-per-object"})
    label: per-object scrape duration (s)
  baseline_s: 60
  inject:
    cluster:
      many_queues: {count: 5000}
  duration_s: 90
  recovery_s: 45
quiz:
  questions:
  - id: ratio
    kind: ratio
    prompt: How much longer did a `/metrics/per-object` scrape take with 5,000 extra queues?
    numerator: [100, 150]
    denominator: [10, 58]
    options:
    - {id: same, label: "About the same (under 1.5×)", max: 1.5}
    - {id: more, label: "Noticeably longer (1.5× to 5×)", min: 1.5, max: 5}
    - {id: lots, label: "Much longer (5× or more)", min: 5}
    explanation: Per-object output has a series for every metric of every queue, so it grows with the number of queues.
    hint: Compare the baseline plateau with the one after the queues appear.
  - id: aggregated
    prompt: "What happened to the plain `/metrics` (aggregated) scrape? Check `scrape_duration_seconds{job=\"rabbitmq\"}` and `scrape_samples_scraped` in Explore."
    options:
    - {id: flat, label: "Roughly unchanged: aggregated output has one series per metric per node, however many queues there are"}
    - {id: same, label: It grew just as much}
    - {id: failed, label: It started failing}
    answer: flat
    explanation: That's why aggregated is the default. Per-queue detail comes from `/metrics/detailed`, limited to the families and vhosts you need.
  - id: prod
    prompt: Your team's cluster has 30,000 queues and Prometheus scrapes `/metrics/per-object` every 15 s from all nodes. What's the risk?
    options:
    - {id: cost, label: "Scrapes that take seconds of node CPU each, millions of series in Prometheus, and timeouts that leave gaps exactly when the node is busy"}
    - {id: none, label: "None: metrics are read-only"}
    - {id: disk, label: It fills RabbitMQ's disk}
    answer: cost
    explanation: "Scrape aggregated `/metrics` for dashboards and alerts, and `/metrics/detailed` with `family=queue_coarse_metrics` (and a `vhost` filter) for per-queue depth. Reach for per-object only on demand."
---

It is tempting to assume that scraping metrics is "read-only" and therefore
free. On RabbitMQ, **how** you scrape can turn your monitoring system into a
self-inflicted outage.

The `/metrics/per-object` endpoint emits a separate time series for **every**
metric of **every** queue, channel, and connection on the node. On a laptop
with ten queues, that response is tiny and instantaneous. On a production
cluster with thousands of queues, each scrape forces the Erlang VM to walk
every object, allocate and format hundreds of thousands of text lines, and
stream megabytes over HTTP — while Prometheus or VictoriaMetrics has to parse
and index every series:

| Endpoint | Series count with `N` queues | Scrape cost as `N` grows |
|---|---|---|
| `/metrics` *(aggregated)* | Constant (~100–200 per node) | Flat — barely notices 5,000 extra queues |
| `/metrics/detailed?family=queue_coarse_metrics&vhost=...` | ~4–6 × queues in selected vhost | Linear, but small and bounded to what you need |
| `/metrics/per-object` | Tens of metrics × every queue, channel, and connection | Grows steeply: CPU spikes, high cardinality, scrape timeouts |

Worse, scrape timeouts hit at the **exact moment you need metrics most**:
when a node is already under heavy CPU or memory pressure, slow per-object
scrapes pile up, fail, and leave blank gaps across your dashboards.

## What this experiment measures

This lab scrapes `rmq1`'s `/metrics/per-object` every 15 seconds (and drops
the returned metric samples so they don't bloat storage, keeping only
VictoriaMetrics' own scrape telemetry: `scrape_duration_seconds` and
`scrape_samples_scraped`). Meanwhile, the regular aggregated `/metrics` job
keeps scraping all three nodes as usual.

```text
  0s          60s                   150s          195s
  ├── baseline ┼── 5,000 idle queues ┼── recovery ──┤
```

When you press **Start experiment**:

1. **Baseline (60 s)**: records normal scrape duration on the quiet cluster.
2. **Injection (90 s)**: declares **5,000 idle queues** on `rmq1` in a
   throwaway vhost — no messages, no consumers, just empty queues.
3. **Recovery (45 s)**: deletes the 5,000 queues and watches scrape duration
   drop back to baseline.

After the run finishes, open **Explore** and compare
`scrape_duration_seconds{job="rabbitmq-per-object"}` against the aggregated
`scrape_duration_seconds{job="rabbitmq"}` (and check `scrape_samples_scraped`
for both jobs).

> [!NOTE]
> 5,000 idle queues is modest compared to real multi-tenant clusters that
> hold 20,000–50,000 queues. Even when those queues carry zero traffic,
> scraping `/metrics/per-object` across every node every 15 seconds can burn
> whole CPU cores and generate millions of time series.
