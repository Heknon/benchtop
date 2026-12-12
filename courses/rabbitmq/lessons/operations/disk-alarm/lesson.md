---
title: The disk alarm
summary: Raise one node's free-disk limit above what it has, and see the cluster stop accepting messages.
kind: experiment
minutes: 10
concepts: [disk-alarm, connection-blocked]
assumes: [The memory alarm]
sources:
- "cmd:rabbitmqctl set_disk_free_limit"
- "metric:rabbitmq_alarms_free_disk_space_watermark"
tools: [victoriametrics:explore]
console:
  examples:
  - rabbitmq-diagnostics status
  - rabbitmq-diagnostics alarms
experiment:
  hypothesis: A disk alarm on rmq3 only affects publishers connected to rmq3.
  steady_state:
    backend: victoriametrics
    query: sum(rate(pipeline_published_total[30s]))
    label: orders published/s
    direction: below
    threshold: 25
  baseline_s: 40
  inject:
    cluster:
      disk_limit: {node: rmq3, value: 1000GB}
  duration_s: 60
  recovery_s: 50
quiz:
  questions:
  - id: outcome
    kind: outcome
    prompt: Did the hypothesis hold?
    options:
    - {id: held, label: "Yes, only rmq3's publishers were affected"}
    - {id: rejected, label: "No, publishing stopped everywhere"}
    - {id: aborted, label: The experiment was aborted}
    explanation: Like the memory alarm, a disk alarm on any node blocks publishers on every node.
  - id: why
    prompt: Why does a disk alarm block publishers that never touch rmq3's disk?
    options:
    - {id: anywhere, label: "Any message can be routed to a queue on any node; the only safe rule is to stop accepting messages everywhere"}
    - {id: bug, label: It's a long-standing bug}
    - {id: mirrors, label: Only because of mirrored queues}
    answer: anywhere
    explanation: The publisher's node doesn't know in advance which queues a message will reach. Blocking all publishers is what keeps a node from running out of disk and crashing.
  - id: default
    prompt: "On a VM with a 100 GB data disk, what's wrong with RabbitMQ 3.13's default `disk_free_limit` of 50 MB?"
    options:
    - {id: low, label: "It fires far too late: by 50 MB free, the node may not be able to write what's in memory to disk; set something like 2-5 GB, or `disk_free_limit.relative = 1.5` (times RAM)"}
    - {id: high, label: It fires too early}
    - {id: fine, label: Nothing; it's tuned for VMs}
    answer: low
    explanation: "Production checklists say set the limit at least to the node's RAM (`disk_free_limit.relative = 1.0`), so a full page-out of memory still fits. The lab's nodes use 1 GB."
  - id: check
    prompt: How does the node measure free disk?
    options:
    - {id: poll, label: "It polls free space on the partition holding its data directory, every few seconds (faster as it gets close)"}
    - {id: count, label: It adds up the size of its message store}
    - {id: quota, label: It reads the disk quota from the VM's hypervisor}
    answer: poll
    explanation: Anything else filling that partition (logs, core dumps, another service) triggers the alarm too. Give the data directory its own volume on VMs.
---

Alongside memory, every RabbitMQ node continuously monitors **free disk
space** on the filesystem holding its data directory (Mnesia/Khepri metadata,
message stores, and queue indexes). It polls the OS for free space on that
partition every few seconds — polling more frequently as free space gets
closer to the threshold.

Because RabbitMQ watches the *entire mount point*, anything else filling
that same partition (unrotated logs, core dumps, or another service) will
also trip the alarm. On VMs, always mount RabbitMQ's data directory on its
own dedicated volume.

```text
  Disk monitor (rmq3)
    │  polls free space on data partition
    ▼
  disk_free < disk_free_limit?
    │  YES
    ▼
  Raise disk alarm ──► broadcast to cluster
                         │
                         ▼
               Block all publishers
               (consumers keep draining)
```

### Sizing `disk_free_limit` for production

RabbitMQ 3.13 ships with a default `disk_free_limit` of just **`50MB`**. On
a production VM with gigabytes of RAM and a 100 GB data volume, 50 MB is
dangerously late: if a traffic spike forces RabbitMQ to page messages from
RAM to disk, the partition can hit 100% full before the alarm ever stops
publishers, crashing the node with corrupt or unwritable store files.

Production checklists recommend setting the limit to **at least 1× to 1.5×
the node's RAM** (or several GB absolute), so a full memory page-out always
has room to land safely:

```ini
disk_free_limit.relative = 1.5    # 1.5x total RAM (or e.g. disk_free_limit.absolute = 5GB)
```

### Why one node's disk matters to the whole cluster

When a client publishes a message to `rmq1`, `rmq1` does not know in advance
which exchanges and bindings will route that message — it could land on a
queue (or mirror/quorum replica) stored on `rmq3`. Think about what that
implies for publishers connected to `rmq1` when `rmq3` runs low on disk.

## Run the experiment

Rather than filling up the container's disk, the lab triggers a real disk
alarm on **`rmq3`** by raising its threshold above the disk's capacity:

```sh
rabbitmqctl set_disk_free_limit 1000GB
```

(This is also a safe, reversible way to drill disk-alarm alerting in
staging.)

When you press **Start experiment**, the lab will:

1. Record **40 s** of healthy baseline traffic.
2. Raise **`rmq3`**'s `disk_free_limit` to `1000GB` for **60 s**.
3. Restore the limit and observe **50 s** of recovery.

The order publisher is connected to **`rmq1`**. Before starting, decide
whether you expect `rmq3`'s disk alarm to affect only `rmq3` or the entire
cluster.

> [!TIP]
> During the fault, run `rabbitmq-diagnostics status` on `rmq3` to see
> `disk_free` and `disk_free_limit` side by side, and `rabbitmq-diagnostics alarms`
> to confirm the active alarm.

