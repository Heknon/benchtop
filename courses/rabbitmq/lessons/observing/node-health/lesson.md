---
title: Memory and descriptor headroom
summary: How close is each node to its memory alarm? One query, one row per node.
kind: query
minutes: 6
concepts: [broker-red-use, memory-watermark, file-descriptors]
assumes: [Aggregated and per-object metrics, The memory watermark on a VM]
sources:
- "metric:rabbitmq_process_resident_memory_bytes"
- "metric:rabbitmq_resident_memory_limit_bytes"
query:
  backend: victoriametrics
  language: metricsql
  range_s: 900
  examples:
  - {label: File descriptors used / limit, query: 'rabbitmq_process_open_fds / rabbitmq_process_max_fds'}
  - {label: Free disk / limit, query: 'rabbitmq_disk_space_available_bytes / rabbitmq_disk_space_available_limit_bytes'}
checks:
- id: per-node
  type: query
  title: One row per node
  must_include: [rabbitmq_resident_memory_limit_bytes]
  expect:
    rows: {min: 3, max: 3}
    columns: [node]
- id: answer
  type: query
  title: The fraction of each node's memory watermark still unused
  reference: '1 - rabbitmq_process_resident_memory_bytes{job="rabbitmq"} / rabbitmq_resident_memory_limit_bytes{job="rabbitmq"}'
  tolerance: 0.1
  value_columns: [value]
  hint: "Headroom is 1 minus used over limit, per node: `1 - used / limit`."
  success: A node at 0.0 has its memory alarm on. Alert well before, for example below 0.2 for 5 minutes.
hints:
- "`rabbitmq_process_resident_memory_bytes`: what the node uses. `rabbitmq_resident_memory_limit_bytes`: its watermark in bytes."
- "Dividing two series with the same labels pairs them up node by node."
- "Answer: `1 - rabbitmq_process_resident_memory_bytes{job=\"rabbitmq\"} / rabbitmq_resident_memory_limit_bytes{job=\"rabbitmq\"}`"
---

Message rates and queue depths tell you how traffic is flowing (RED). The
other half of observability is **USE** (**U**tilisation, **S**aturation,
**E**rrors): how close each RabbitMQ **node** is to hitting a hard resource
wall.

Three node-level limits can stop a RabbitMQ cluster cold:

| Resource | Current usage gauge | Limit gauge | What happens at the limit |
|---|---|---|---|
| **Memory** | `rabbitmq_process_resident_memory_bytes` | `rabbitmq_resident_memory_limit_bytes` | Memory alarm fires; **all publishers cluster-wide are blocked** |
| **Disk** | `rabbitmq_disk_space_available_bytes` *(free space)* | `rabbitmq_disk_space_available_limit_bytes` | Disk alarm fires; **all publishers cluster-wide are blocked** |
| **File descriptors** | `rabbitmq_process_open_fds` | `rabbitmq_process_max_fds` | New client connections and inter-node links are refused |

Notice the direction for disk: RabbitMQ exports **available** (free) disk
bytes rather than used bytes, so disk is healthy when the value is well
*above* its limit, whereas memory and file descriptors are healthy when usage
stays well *below* their limits.

## Alert on headroom, not raw bytes

Hard-coding an alert like "memory > 3 GB" is brittle: the moment someone
resizes a VM or adjusts `vm_memory_high_watermark`, the threshold silently
becomes wrong — either paging too early or letting the node hit its alarm
without warning.

Because RabbitMQ exports both current usage **and** the active limit as
gauges, you can compute **headroom** as a unitless fraction:

- **Utilisation** = `used / limit` (`0.0` = empty, `1.0` = alarm triggered).
- **Headroom** = `1 - used / limit` (`1.0` = completely free, `0.0` = alarm
  triggered).

A headroom alert like "below `0.2` (less than 20% left) for 5 minutes" works
identically on a 1 GB lab container and a 64 GB production node.

## Per-node matching in MetricsQL

When you divide two gauges that share the exact same labels — here both
metrics come from `{job="rabbitmq"}` and carry a `node` label (`rmq1`, `rmq2`,
`rmq3`) — MetricsQL automatically **pairs them up node by node** and returns
one result row per node. There is no need for `sum()` or `by (node)`.

Never average memory headroom across the cluster. Queue leaders and client
connections rarely spread evenly across nodes, so one node can be at `0.05`
headroom while the other two sit comfortably at `0.60`. And because a
resource alarm on **any single node** blocks publishers connected to **every**
node in the cluster, your cluster is only as safe as its tightest node.

## Try it

Write a query returning, for each node, the fraction of its memory watermark
that is still **unused** (`1.0` = nothing used, `0.0` = memory alarm). Filter
by `{job="rabbitmq"}` so you get one clean row per node.

> [!TIP]
> Check the example queries for file descriptors and free disk too. Together,
> these three headroom ratios give you early warning minutes or hours before
> an alarm blocks traffic.
