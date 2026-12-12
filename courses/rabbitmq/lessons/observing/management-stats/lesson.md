---
title: The cost of statistics
summary: The management plugin's stats, the Prometheus plugin's metrics, and when each costs you.
kind: quiz
minutes: 6
concepts: [management-stats, prometheus-endpoints]
assumes: [Aggregated and per-object metrics]
sources:
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#collect_statistics_interval"
- "deploy/rabbitmq/rabbitmq.conf"
quiz:
  questions:
  - id: where
    prompt: Where do the management UI's message rates and queue counts come from?
    options:
    - {id: stats, label: "Each node's management agent collects stats events from channels, queues and connections every `collect_statistics_interval` (5 s by default) and keeps them in memory on that node; the API aggregates them on request"}
    - {id: prom, label: From the Prometheus plugin's `/metrics` endpoint}
    - {id: disk, label: From a statistics database on disk}
    answer: stats
    explanation: "This lab sets `collect_statistics_interval = 1000` (1 s) so short lesson runs show up quickly. That's five times the default work."
  - id: cost
    prompt: On a cluster with 20,000 queues and 5,000 connections, what does the management stats system cost?
    options:
    - {id: real, label: "Memory and CPU on every node, growing with the number of objects; the API's `/api/queues` call can take seconds and allocate a lot"}
    - {id: none, label: Nothing measurable}
    - {id: oneoff, label: Only disk space}
    answer: real
    explanation: "`rabbitmq-diagnostics memory_breakdown` shows it as `mgmt_db`. Dashboards that poll `/api/queues` every few seconds make it worse."
  - id: disable
    prompt: Some large clusters set `management_agent.disable_metrics_collector = true`. What do they give up?
    options:
    - {id: ui, label: "Rates and counts in the management UI and HTTP API; Prometheus metrics keep working, and the UI still manages topology"}
    - {id: prom, label: The Prometheus metrics too}
    - {id: all, label: The management UI entirely}
    answer: ui
    explanation: The Prometheus plugin reads core metrics directly, not the management stats. That's why the docs recommend Prometheus for monitoring and the UI for managing.
  - id: interval
    prompt: A team lowers `collect_statistics_interval` from 5000 to 500 ms "for better graphs". What happens?
    options:
    - {id: tenx, label: "Every channel, queue and connection emits stats ten times as often: more CPU and memory on every node, for graphs nobody reads at that resolution"}
    - {id: better, label: Better graphs at no cost}
    - {id: prom, label: Prometheus scrapes become ten times faster}
    answer: tenx
    explanation: Leave it at the default in production. Use Prometheus with a sensible scrape interval for resolution.
  - id: tool
    prompt: Which tool answers "which queue is backing up right now" most cheaply on a big cluster?
    options:
    - {id: detailed, label: "Prometheus `/metrics/detailed?family=queue_coarse_metrics` (optionally per vhost), or `rabbitmqctl list_queues name messages` on demand"}
    - {id: perobj, label: "`/metrics/per-object` every 5 s"}
    - {id: api, label: "Polling `/api/queues` every second"}
    answer: detailed
    explanation: Ask for exactly the numbers you need. `queue_coarse_metrics` has depth (ready, unacked) per queue and little else.
---

RabbitMQ ships with **two completely separate telemetry systems**. Because
both show message rates and queue counts, it is easy to assume the Prometheus
plugin just wraps the Management UI's data — or that polling the Management
HTTP API is just as cheap as scraping Prometheus. Neither is true, and on a
large cluster the architectural difference shows up directly in memory and
CPU usage.

```text
  Path 1 — Management stats (pushed to RAM on a timer)
  objects ──(every 5s)──▶ mgmt_db (RAM) ──▶ /api/* & UI

  Path 2 — Prometheus plugin (pulled on scrape)
  Erlang core counters ───(on scrape)───▶ /metrics*
```

## How the management stats collector works

When the management plugin is enabled, every queue, channel, and connection
process periodically emits statistics events into an in-memory store on its
node called `mgmt_db`. How often they emit is controlled by
`collect_statistics_interval` (**5000 ms / 5 s** by default).

When someone opens the Management UI or calls `/api/queues`, the node serving
that HTTP request fetches stats from every node's `mgmt_db` and aggregates
them on the fly. Nothing is written to a disk database — it all lives in
Erlang memory, visible as `mgmt_db` in `rabbitmq-diagnostics memory_breakdown`.

| Aspect | Management stats (`mgmt_db` / `/api/*`) | Prometheus plugin (`/metrics*`) |
|---|---|---|
| **Data path** | Every object pushes events into in-memory `mgmt_db` on a timer | Reads core Erlang counters directly when scraped |
| **Scaling with objects** | Memory and CPU grow with total queues, channels, and connections | `/metrics` stays O(1); `/metrics/detailed` scales only with selected families/vhosts |
| **Polling cost** | Frequent `/api/queues` calls allocate heavily and can take seconds | Cheap for `/metrics` and targeted `/metrics/detailed` |
| **Best used for** | Interactive admin & topology management | Production dashboards, history, and alerting |

## Three common production mistakes

1. **Lowering `collect_statistics_interval` for "better graphs".** Cutting
   the interval from `5000` ms to `500` ms makes every single queue, channel,
   and connection emit stats **ten times as often**, burning CPU and RAM on
   every node for UI sparklines nobody watches at sub-second resolution.
   (This lab sets `collect_statistics_interval = 1000` only because it has a
   handful of objects and short lessons; keep the default in production and
   rely on Prometheus for resolution.)
2. **Polling `/api/queues` from monitoring scripts.** Treating the HTTP API
   as a metrics backend forces cluster-wide aggregation and large JSON
   serialisation on every poll. To find a backing-up queue cheaply on a large
   cluster, scrape `/metrics/detailed?family=queue_coarse_metrics` (filtered
   by vhost), or run `rabbitmqctl list_queues name messages` on demand.
3. **Assuming Prometheus needs the management collector.** Because the
   Prometheus plugin reads core metrics directly, high-scale clusters often
   set `management_agent.disable_metrics_collector = true` to eliminate
   `mgmt_db` overhead altogether. You give up rates and counts in the
   Management UI and HTTP API, while **keeping** full Prometheus metrics and
   all UI/API topology management (declaring queues, policies, and users).

> [!TIP]
> Follow the RabbitMQ team's own rule of thumb: use **Prometheus** for
> monitoring and alerting, and use the **Management UI** for managing
> topology. Test your understanding with the questions below.
