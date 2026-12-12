---
title: Will the cluster survive a consumer outage?
summary: Let a backlog build as if every consumer were down, and watch memory headroom on the queue's node.
kind: experiment
minutes: 10
concepts: [capacity-planning, long-queues]
assumes: [Why queues should be short, The memory alarm]
sources:
- "metric:rabbitmq_alarms_memory_used_watermark"
- "metric:rabbitmq_queue_messages_paged_out"
tools: [victoriametrics:explore]
experiment:
  hypothesis: A backlog of persistent 1 KB messages building at full speed for a minute keeps rmq1's memory below 80% of its watermark.
  steady_state:
    backend: victoriametrics
    query: max(rabbitmq_process_resident_memory_bytes{node="rmq1"} / rabbitmq_resident_memory_limit_bytes{node="rmq1"})
    label: rmq1 memory / watermark
    threshold: 0.8
    abort_at: 0.95
  baseline_s: 30
  inject:
    cluster:
      perf_test:
        seconds: 60
        args: [--uri, "amqp://guest:guest@rmq1:5672", -x, "2", -y, "0", -u, perf.backlog, -s, "1000", -f, persistent, -c, "200", -ad, "false"]
  duration_s: 60
  recovery_s: 30
quiz:
  questions:
  - id: outcome
    kind: outcome
    prompt: Did the hypothesis hold?
    options:
    - {id: held, label: "Yes, memory stayed below 80% of the watermark"}
    - {id: rejected, label: "No, it crossed 80%"}
    - {id: aborted, label: The experiment was aborted}
    explanation: The backlog grew by hundreds of thousands of messages and rmq1's memory barely moved.
  - id: where
    prompt: Where did the backlog go? (Look at `rabbitmq_detailed_queue_messages_paged_out` or the queue's page in the management UI.)
    options:
    - {id: disk, label: "To disk: 3.13 classic queues keep only a small window of messages in memory and page the rest out early"}
    - {id: memory, label: It stayed in memory, close to the watermark}
    - {id: dropped, label: Most of it was dropped}
    answer: disk
    explanation: "That changed in 3.12. On older 3.x versions, a non-lazy classic queue kept messages in memory until memory pressure forced paging, which is why lazy queues existed."
  - id: limit
    prompt: So what limits how long your cluster survives a consumer outage at 50,000 msg/s?
    options:
    - {id: disk, label: "Mostly free disk on the queue's node (and its mirror's): at 50k/s of 2 KB that's about 100 MB/s, 360 GB an hour, against `disk_free_limit`"}
    - {id: memory, label: Memory, as before}
    - {id: nothing, label: Nothing; queues are unlimited}
    answer: disk
    explanation: "Work it out before you need it: rate × size × outage length, per node, with mirrors counted. Then decide whether a `max-length` / `max-length-bytes` policy with dead-lettering or `reject-publish` should cap it instead of a disk alarm stopping everything."
  - id: other
    prompt: Besides space, what does a huge backlog cost when consumers come back?
    options:
    - {id: io, label: "Disk reads to page messages back in, slower restarts (index rebuild) and, for mirrored queues, a long blocking sync on any mirror that restarts"}
    - {id: none, label: Nothing; it drains at the normal rate}
    - {id: order, label: Messages are delivered out of order}
    answer: io
    explanation: Drain rate after an outage is often lower than normal throughput because every message comes off disk.
---

Imagine a bad deploy or a downstream database outage stops every consumer
at once, while upstream publishers keep sending traffic at full speed.
Messages start piling up immediately. **How long until RabbitMQ hits a
resource alarm—and which resource runs out first?**

## Memory vs. disk during a consumer outage

RabbitMQ protects itself with two cluster-wide resource alarms: a
**memory alarm** (`vm_memory_high_watermark`) and a **disk alarm**
(`disk_free_limit`). When *any* node crosses either threshold, the cluster
blocks **every publisher** until space is freed.

Historically on older RabbitMQ 3.x releases, classic queues held messages
in RAM until memory pressure forced emergency paging to disk—causing
sudden latency spikes and memory alarms during consumer outages, which is
why operators used to configure "lazy queues" explicitly. RabbitMQ 3.12
changed how classic queues manage memory and paging; in this experiment,
you will measure how RabbitMQ 3.13 actually behaves when a backlog grows
unchecked.

Regardless of where messages sit, a high-rate outage consumes storage
fast: at 50,000 msg/s of 2 KB messages, a single queue accumulates
**100 MB/s**—**360 GB per hour**—on its leader node and on every mirror.
In production, operators often pair capacity planning with queue length
policies (`max-length` or `max-length-bytes`, using dead-lettering or
`reject-publish`) so one broken consumer group cannot trigger a
cluster-wide alarm.

## The hidden costs after consumers return

Surviving the outage without hitting an alarm is only half the story. A
massive backlog carries steep operational costs even after consumers come
back online:

- **Slower drain rates:** messages paged to disk must be read back off
  disk to deliver, adding read I/O that often caps drain throughput well
  below normal steady-state rates.
- **Longer node restarts:** rebuilding queue indices across millions of
  queued messages delays recovery if a broker restarts.
- **Blocking mirror sync:** for mirrored classic queues, restarting a
  mirror while a huge backlog sits in the queue triggers a long blocking
  synchronization.

## Run the experiment

When you press **Start experiment**, the lab records 30 seconds of
baseline, then runs PerfTest with **2 producers and 0 consumers** into a
durable queue (`perf.backlog`) on **rmq1** for 60 seconds, sending
persistent 1 KB messages with publisher confirms (`-c 200`).

The chart tracks `rmq1`'s resident memory as a fraction of its memory
watermark (auto-aborting at `0.95` to protect the node). While it runs:

1. Watch `rmq1`'s memory curve against the `0.8` threshold line.
2. Open the Management UI's **Queues** tab (or query
   `rabbitmq_detailed_queue_messages_paged_out` in Explore) to see where
   the growing backlog is actually going.

The lab cleans up `perf.backlog` automatically when the run finishes.
