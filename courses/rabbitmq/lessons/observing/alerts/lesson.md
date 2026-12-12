---
title: Alerts worth waking up for
summary: Four alert rules that catch the incidents you've investigated, before a team channel does.
kind: task
minutes: 15
concepts: [key-metrics, connection-blocked, poison-messages]
assumes: [A cluster dashboard]
sources:
- "metric:rabbitmq_alarms_memory_used_watermark"
- "metric:rabbitmq_global_messages_unroutable_dropped_total"
tools: ["victoriametrics:grafana"]
checks:
- id: alarm
  type: backend
  backend: victoriametrics
  verify: grafana_alert_rule
  title: "A rule titled like \"resource alarm\" that fires on memory or disk alarms"
  title_contains: resource alarm
  expr_contains: [rabbitmq_alarms_]
- id: unroutable
  type: backend
  backend: victoriametrics
  verify: grafana_alert_rule
  title: "A rule titled like \"unroutable\" on dropped messages"
  title_contains: unroutable
  expr_contains: [unroutable_dropped]
- id: redelivery
  type: backend
  backend: victoriametrics
  verify: grafana_alert_rule
  title: "A rule titled like \"redelivery\" on the redelivery ratio"
  title_contains: redelivery
  expr_contains: [redelivered, delivered]
- id: no-consumers
  type: backend
  backend: victoriametrics
  verify: grafana_alert_rule
  title: "A rule titled like \"no consumers\" for queues with messages and no consumers"
  title_contains: no consumers
  expr_contains: [messages_ready, consumers]
hints:
- "Grafana: **Alerting → Alert rules → New alert rule**. Query in *Code* mode, then a *Threshold* expression, a folder and an evaluation group."
- "Resource alarm: `max(rabbitmq_alarms_memory_used_watermark) + max(rabbitmq_alarms_free_disk_space_watermark)`, above 0 for 1 m."
- "No consumers: `sum by (queue) (rabbitmq_detailed_queue_messages_ready) > 0 unless sum by (queue) (rabbitmq_detailed_queue_consumers) > 0`, for 10 m."
---

An alert has one job: **tell a human that action is needed right now.** Every
alert that fires for a harmless blip or a self-healing restart erodes trust in
the pager. Once engineers expect pages to be noise, they snooze them — and
miss the real outage.

For a RabbitMQ cluster, just **four well-chosen rules** catch the vast
majority of production incidents (including every failure mode you'll
investigate in the incidents pack):

| Alert | Signal to evaluate | `For` | Why it deserves a page |
|---|---|---|---|
| **Resource alarm** | `rabbitmq_alarms_memory_used_watermark` or `..._free_disk_space_watermark` > `0` | `1m` | Every publisher across the whole cluster is already blocked |
| **Unroutable drops** | `rate(rabbitmq_global_messages_unroutable_dropped_total[5m]) > 0` | `5m` | Messages are silently vanishing despite publisher confirms |
| **Redelivery storm** | Redelivery ratio (`redelivered / delivered`) > `0.1` | `5m` | A poison message loop or crash-looping consumer fleet |
| **No consumers** | Per-queue `messages_ready > 0` with `consumers == 0` | `10m` | A worker fleet stopped consuming while work piles up |

## Why the `For` duration matters

The `For` (pending) window is your main defence against false alarms:

- **1 minute for resource alarms**: a memory or disk alarm is an active
  outage — publishers are blocked *now*, so don't wait.
- **5 minutes for redeliveries and unroutable drops**: long enough to ride
  out a rolling deploy or brief transient glitch, short enough to catch a
  broken release quickly.
- **10 minutes for no consumers**: avoids paging during short worker restarts
  or brief polling gaps. In production, also exclude known `basic.get` batch
  queues and dead-letter queues (using a naming convention or separate vhost)
  so they never wake you up.

## What should *not* page anyone

Keep these on your dashboard, not on your pager:

- **CPU above 80%**: a busy broker pushing traffic with healthy headroom and
  zero backlog is doing its job, not failing.
- **Queue depth above a fixed count**: a nightly batch job dropping 20,000
  messages that drain cleanly in two minutes is normal work, not an incident.
  Alert on missing consumers or sustained growth, not raw size alone.
- **A single node restart the cluster absorbed**: if quorum or mirrored
  queues failed over cleanly and traffic kept flowing, send a daytime
  notification or ticket — don't wake someone at 3 a.m.

## Try it

In Grafana (**Alerting → Alert rules → New alert rule**), create four alert
rules whose titles contain:

1. **resource alarm** (firing on `rabbitmq_alarms_` memory or disk alarms)
2. **unroutable** (firing on `unroutable_dropped` rate)
3. **redelivery** (firing on the redelivery ratio using both `redelivered`
   and `delivered`)
4. **no consumers** (firing on queues with `messages_ready` and zero
   `consumers`)

Save all four rules, then press **Verify**.

> [!TIP]
> Never trust an alert you haven't seen fire. Run the scenarios in the
> incidents pack to watch these rules trip on real broker failures — a rule
> with a subtle label mismatch or wrong threshold can stay silently green
> through an actual outage.
