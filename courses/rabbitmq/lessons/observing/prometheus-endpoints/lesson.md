---
title: Aggregated and per-object metrics
summary: The three Prometheus endpoints every node serves, and a first query for the cluster's publish rate.
kind: query
minutes: 8
concepts: [prometheus-endpoints, key-metrics]
assumes: []
sources:
- "target/plugins/rabbitmq_prometheus-3.13.7/ebin/rabbit_prometheus_handler.beam"
- "deploy/victoriametrics/scrape.yaml"
query:
  backend: victoriametrics
  language: metricsql
  range_s: 900
  examples:
  - {label: Messages published into each node, query: 'sum by (node) (rate(rabbitmq_global_messages_received_total[1m]))'}
  - {label: Ready messages per queue (detailed endpoint), query: 'sum by (queue) (rabbitmq_detailed_queue_messages_ready{vhost="pipeline"})'}
checks:
- id: counter
  type: query
  title: Use the global received counter with `rate()`
  must_include: [rabbitmq_global_messages_received_total, rate(]
  mistakes:
  - {pattern: 'rabbitmq_detailed_', message: "The detailed endpoint is scraped only for the `pipeline` vhost here; the global counters cover every vhost."}
  - {pattern: 'pipeline_published', message: "That's the application's own counter. Measure the broker: it sees every publisher, not just this one."}
- id: answer
  type: query
  title: Messages per second published into the whole cluster
  reference: 'sum(rate(rabbitmq_global_messages_received_total[1m]))'
  tolerance: 0.15
  expect:
    rows: {min: 1, max: 1}
  hint: "Each node reports what its own clients published. Rate each node's counter, then sum across nodes: `sum(rate(...[1m]))`."
  success: About 40 a second from the order publisher, plus whatever lessons are running.
hints:
- "Counters only go up. `rate(x[1m])` turns them into per-second rates."
- "The series has a `node` label. `sum(...)` with no `by` adds the nodes together."
- "Answer: `sum(rate(rabbitmq_global_messages_received_total[1m]))`"
---

Every RabbitMQ node with the `rabbitmq_prometheus` plugin enabled serves
Prometheus-format metrics on port **15692**. Rather than forcing a single
trade-off between detail and cost, the plugin exposes three distinct
endpoints:

| Endpoint | What it returns | Cardinality & cost | When to use |
|---|---|---|---|
| `/metrics` | **Aggregated**: one series per metric per node (queue totals summed together) | Small and constant, regardless of queue count | Default base for cluster dashboards and most alerts |
| `/metrics/detailed?family=...&vhost=...` | **Selective per-object**: only the metric families and vhosts you ask for | Scales only with what you explicitly filter | Per-queue depth, consumers, and utilisation on key vhosts |
| `/metrics/per-object` | **Everything per object**: every metric for every queue, channel, and connection | Explodes with object count; can stall scrapes on big clusters | Ad-hoc debugging or tiny clusters only |

In production, you pair `/metrics` (cheap, always-on cluster coverage) with
targeted `/metrics/detailed` scrapes for the few per-queue metrics and vhosts
you actually alert on. This lab's VictoriaMetrics scraper is configured the
same way:

```text
  rmq1 :15692 ──┐  /metrics (all vhosts, aggregated)
  rmq2 :15692 ──┼─▶ VictoriaMetrics (adds node="rmq1|2|3")
  rmq3 :15692 ──┘  /metrics/detailed (pipeline vhost only)
```

```yaml
- job_name: rabbitmq             # /metrics, every node
- job_name: rabbitmq-detailed    # /metrics/detailed, family=queue_coarse_metrics,...
  params: {vhost: [pipeline]}    #   only the pipeline vhost
```

## Reading the global message counters

The aggregated endpoint exports a family of protocol-level counters named
`rabbitmq_global_messages_*_total`:

- `received_total`: messages published into the node by clients.
- `routed_total`: messages that matched at least one binding and entered a queue.
- `delivered_total` / `acknowledged_total`: messages handed to consumers and acked.
- `confirmed_total`: publishes confirmed back to publishers using confirms.
- `redelivered_total` / `unroutable_dropped_total`: failure and drop signals.

Notice the `_total` suffix. In Prometheus and MetricsQL, `_total` marks a
**counter** — a number that only goes up while the node is running and resets
to zero if the node restarts. Plotting a raw counter shows a climbing
staircase since boot, not current traffic.

To turn a counter into throughput (messages per second), wrap it in
`rate(metric[1m])`. `rate()` calculates the per-second average increase over
the chosen lookback window (`1m`) and automatically compensates for counter
resets when a node restarts.

## Aggregating across a cluster

Each RabbitMQ node only counts messages published on **its own** client
connections, so a query for `rabbitmq_global_messages_received_total` returns
three separate time series — one per `node` label (`rmq1`, `rmq2`, `rmq3`).

To get a single cluster-wide publish rate, compute `rate()` on each node's
counter **first**, and then wrap the result in `sum(...)` without a `by`
clause so all nodes collapse into one number. Always keep `rate()` inside
`sum()`: if one node restarts and its counter drops to zero, `rate()` handles
the reset cleanly per node, whereas summing raw counters first would turn a
restart into a bogus negative spike.

## Try it

Write a query that returns **one number**: messages per second published into
the entire cluster right now.

> [!NOTE]
> The management plugin's web UI displays message rates too, but it collects
> them through a separate in-memory statistics system. Always build dashboards
> and alerts on the Prometheus endpoints — they read core Erlang counters
> directly and do not depend on the management stats collector.
