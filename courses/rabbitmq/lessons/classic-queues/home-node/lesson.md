---
title: A queue lives on one node
summary: Stop one node of the cluster and see which services notice.
kind: experiment
minutes: 10
concepts: [cq-home-node, cluster-metadata]
assumes: [The AMQP model]
tools: [victoriametrics:explore]
console:
  examples:
  - rabbitmqctl list_queues -p pipeline name node state messages
  - rabbitmqctl cluster_status
experiment:
  hypothesis: The email service keeps processing orders when rmq3 stops, because email's queue lives on rmq1.
  steady_state:
    backend: victoriametrics
    query: sum(rate(pipeline_processed_total{role="email"}[30s]))
    label: email orders/s
    direction: below
    threshold: 25
  baseline_set:
    orders: {ha_pattern: "^$"}
  baseline_s: 45
  inject:
    cluster: {node_stop: rmq3}
  duration_s: 60
  recovery_s: 60
quiz:
  questions:
  - id: outcome
    kind: outcome
    prompt: Did the hypothesis hold?
    options:
    - {id: held, label: "Yes, email kept processing"}
    - {id: rejected, label: "No, email's rate dropped below the limit"}
    - {id: aborted, label: The experiment was aborted}
    explanation: Email's queue lives on rmq1, so losing rmq3 didn't touch it.
  - id: who
    prompt: Which service stopped processing while rmq3 was down? Check in Grafana (`pipeline_processed_total` by `role`).
    options:
    - {id: shipping, label: "`shipping`"}
    - {id: billing, label: "`billing`"}
    - {id: email, label: "`email`"}
    - {id: none, label: None of them}
    answer: shipping
    explanation: The `shipping` queue was declared on rmq3. Its consumers reconnected to rmq1 and rmq2 within a second, but the queue itself wasn't there.
  - id: metadata
    prompt: While rmq3 was down, could a client on rmq1 still see that a queue named `shipping` exists?
    options:
    - {id: "yes", label: "Yes: queue definitions are cluster metadata, replicated to every node; only the queue's process and messages live on rmq3"}
    - {id: "no", label: "No: the queue disappears from the cluster until rmq3 returns"}
    - {id: moved, label: "Yes, because the cluster moved it to rmq1"}
    answer: "yes"
    explanation: >-
      Exchanges, bindings, users, policies and queue *definitions* are on
      every node. A classic queue's *process* and *messages* are on one node.
      Declaring or consuming `shipping` from rmq1 fails with `NOT_FOUND -
      home node 'rabbit@rmq3' of durable queue 'shipping' ... is down or
      inaccessible`.
  - id: backlog
    prompt: Shipping had messages waiting (persistent, in a durable queue) when rmq3 stopped. What happened to them?
    options:
    - {id: back, label: They came back when rmq3 started again}
    - {id: lost, label: They were lost}
    - {id: moved, label: They were delivered from rmq1 meanwhile}
    answer: back
    explanation: "A durable queue's persistent messages are on rmq3's disk. They return with the node, after the downtime. Orders routed to `shipping` while it was down had nowhere to go."
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_queue_location.beam"
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#queue_master_locator"
- "course/evidence/node_failure.py"
---

Every classic queue in RabbitMQ lives on **one node**—its **home node**
(shown as **Node** in the Management UI). That single node hosts the queue's
Erlang process, its in-memory state, and its on-disk messages.

What *is* shared across the cluster is **cluster metadata**: exchanges,
bindings, virtual hosts, users, policies, and **queue definitions** (including
which node owns each queue). Every node keeps a full copy of this metadata.

Because every node knows where every queue lives, clients can connect to
**any** node in the cluster. If a publisher or consumer connects to `rmq1` and
targets a queue whose home node is `rmq3`, `rmq1` looks up the queue in its
local metadata and transparently forwards the AMQP frames over the internal
cluster link:

```text
  Cluster metadata (exchanges, bindings, defs) on ALL nodes

  Client -> [ rmq1 ] ---- Erlang link ----> [ rmq3 ]
            no queue                        shipping queue
            (forwards)                      (process + disk)
```

This split explains what happens when a node goes down:

- **Queues on surviving nodes** keep running normally. Clients that were
  connected to the dead node simply reconnect to a surviving node and resume.
- **Queues whose home node is down** become unavailable. Surviving nodes still
  know the queue exists (its definition is in cluster metadata), so they do
  *not* recreate or move it elsewhere. Instead, trying to declare or consume it
  fails with `NOT_FOUND - home node ... is down or inaccessible`, and newly
  published messages routed to it have nowhere to go.
- **Persistent messages in durable queues** sit safely on the stopped node's
  local disk. They aren't lost or migrated; they return when that node comes
  back online.

In this lab's `pipeline` vhost, the queues are spread across all three nodes:

| Queue | Home node |
|---|---|
| `email`, `reporting`, `orders.dead` | `rmq1` |
| `billing` | `rmq2` |
| `shipping` | `rmq3` |

Normally the pipeline's queues are **mirrored** by a policy (covered in the
next module). For this experiment, the lab temporarily turns mirroring off so
you can observe plain, single-node classic queue behavior.

## Run the experiment

Press **Start experiment** to run three phases:

1. **Baseline (45 s):** all services process orders normally while mirroring is
   disabled.
2. **Fault (60 s):** the lab stops **`rmq3`** cleanly. Watch the chart (which
   plots `email`'s processing rate) and check Grafana's
   `pipeline_processed_total` by `role` to see which services continue and
   which drop to zero.
3. **Recovery (60 s):** `rmq3` starts back up and rejoins the cluster.

While the fault is active, inspect the cluster from the console:

- `rabbitmqctl list_queues -p pipeline name node state messages` — check each
  queue's home `node` and whether its `state` is `running` or `down`.
- `rabbitmqctl cluster_status` — compare `Disk Nodes` against `Running Nodes`.

> [!NOTE]
> Mirroring is automatically re-enabled when the experiment finishes.

