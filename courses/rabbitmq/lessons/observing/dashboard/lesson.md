---
title: A cluster dashboard
summary: "Build the on-call dashboard: traffic, failures, backlog and headroom, one screen."
kind: task
minutes: 15
concepts: [broker-red-use, key-metrics]
assumes: [Publish, deliver, ack and redeliver, Memory and descriptor headroom, Queues that are falling behind]
sources:
- "plugins/backends/victoriametrics/grafana/dashboards/rabbitmq-overview.json"
tools: ["victoriametrics:grafana", "victoriametrics:dashboards"]
checks:
- id: saved
  type: backend
  backend: victoriametrics
  verify: grafana_dashboard
  title: A saved dashboard titled "On call" with at least 5 panels
  title_contains: On call
  min_panels: 5
- id: traffic
  type: backend
  backend: victoriametrics
  verify: grafana_dashboard
  title: Panels for publish and deliver rates
  title_contains: On call
  panel_expr_contains: [rabbitmq_global_messages_received_total, rabbitmq_global_messages_delivered_total]
- id: failures
  type: backend
  backend: victoriametrics
  verify: grafana_dashboard
  title: A panel for redeliveries
  title_contains: On call
  panel_expr_contains: [redelivered]
- id: backlog
  type: backend
  backend: victoriametrics
  verify: grafana_dashboard
  title: A panel for the backlog (ready messages)
  title_contains: On call
  panel_expr_contains: [messages_ready]
- id: headroom
  type: backend
  backend: victoriametrics
  verify: grafana_dashboard
  title: A panel for memory headroom against the watermark
  title_contains: On call
  panel_expr_contains: [rabbitmq_resident_memory_limit_bytes]
hints:
- "In Grafana: **Dashboards → New → New dashboard → Add visualization**, pick the VictoriaMetrics data source, type the query in *Code* mode."
- "Reuse the queries from the previous lessons: publish and deliver rates, the redelivery ratio, ready messages by queue, memory used over limit."
- "Nothing is checked until you **Save dashboard** with a title containing \"On call\". The provisioned *RabbitMQ · cluster overview* has examples: open a panel's menu → *Edit*."
---

A good on-call dashboard is designed for one moment: **3 a.m., half-awake,
trying to tell within ten seconds what is broken.** The RabbitMQ Prometheus
endpoint exports hundreds of metrics, and the temptation is to graph all of
them. Resist it. A 40-panel wall of charts slows you down when every minute
counts — even the provisioned *RabbitMQ · cluster overview* dashboard is
busier than a primary on-call screen should be.

Instead, organise one screen around the **four questions** every RabbitMQ
incident boils down to, laid out top-left to bottom-right so your eyes move
from customer-facing symptoms (RED) to node resource limits (USE):

```text
  ┌──────────────────────────┬──────────────────────────┐
  │ 1. TRAFFIC FLOW (RED)    │ 2. FAILURES (RED)        │
  │ Publish & deliver rates  │ Redelivery ratio / drops │
  ├──────────────────────────┼──────────────────────────┤
  │ 3. BACKLOG (RED)         │ 4. HEADROOM (USE)        │
  │ Ready msgs per queue     │ Memory vs watermark      │
  └──────────────────────────┴──────────────────────────┘
```

1. **Is traffic flowing?** Cluster-wide publish rate
   (`rabbitmq_global_messages_received_total`) alongside delivery rate
   (`rabbitmq_global_messages_delivered_total`) — and acks/confirms if you
   want the full pipeline. If publishes drop to zero, look upstream or check
   for resource alarms; if deliveries fall below publishes, consumers aren't
   keeping up.
2. **Is anything failing?** Redeliveries (ideally the redelivery ratio from
   *Publish, deliver, ack and redeliver*), plus unroutable drops and
   dead-letters. Any sustained rise points straight to broken consumers or
   routing bugs.
3. **Is it keeping up?** Ready messages per queue
   (`rabbitmq_detailed_queue_messages_ready`) — optionally paired with
   consumers per queue. This pinpoints *which* queue is accumulating backlog
   instead of hiding it inside a cluster total.
4. **How close is it to stopping?** Per-node memory headroom against
   `rabbitmq_resident_memory_limit_bytes` (plus free disk headroom, open file
   descriptors, and active alarms). Remember: never average across nodes,
   because one node hitting its watermark blocks the entire cluster.

## Writing dashboard-friendly queries

In Grafana panels, replace fixed windows like `[1m]` with
`[$__rate_interval]`:

```promql
sum(rate(rabbitmq_global_messages_received_total[$__rate_interval]))
```

`$__rate_interval` automatically scales to at least four times the scrape
interval and adjusts when you zoom out to a 24-hour or 7-day range — avoiding
empty gaps when zoomed in and noisy jagged lines when zoomed out.

## Try it

Open Grafana and build a new dashboard titled **On call** with **at least
five panels** covering:

- publish rate (`rabbitmq_global_messages_received_total`)
- deliver rate (`rabbitmq_global_messages_delivered_total`)
- redeliveries (`...redelivered...`)
- queue backlog (`...messages_ready...`)
- memory headroom against the watermark (`rabbitmq_resident_memory_limit_bytes`)

Save the dashboard, then press **Verify**.

> [!TIP]
> Want to see how a panel is wired up? Open the provisioned *RabbitMQ ·
> cluster overview* dashboard, click a panel's menu → **Edit**, and inspect
> its query in **Code** mode — then keep your own **On call** dashboard lean
> and focused.
