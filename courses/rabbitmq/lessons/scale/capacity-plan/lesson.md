---
title: Sizing for an outage
summary: Work out how big the backlog gets when consumers stop at 50,000 msg/s, and which resource runs out first.
kind: quiz
minutes: 12
sources:
- "metric:rabbitmq_queue_messages_bytes"
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#vm_memory_high_watermark.relative"
concepts: [capacity-planning, long-queues]
assumes: [The memory watermark on a VM]
quiz:
  questions:
  - id: backlog
    prompt: >-
      Publishers send 50,000 msg/s. A bad deploy stops every consumer for 10
      minutes; publishers keep going. How many messages are waiting when the
      consumers come back?
    options:
    - {id: "3m", label: "3,000,000"}
    - {id: "30m", label: "30,000,000"}
    - {id: "300m", label: "300,000,000"}
    - {id: "500k", label: "500,000"}
    answer: "30m"
    explanation: 50,000 msg/s × 600 s = 30,000,000 messages.
    hint: Rate times duration. Ten minutes is 600 seconds.
  - id: bytes
    prompt: The average message body is 1 KB (call it 1,000 bytes). How much message data is that, before mirroring?
    options:
    - {id: "3gb", label: "3 GB"}
    - {id: "30gb", label: "30 GB"}
    - {id: "300gb", label: "300 GB"}
    - {id: "30mb", label: "30 MB"}
    answer: "30gb"
    explanation: >-
      30,000,000 × 1,000 bytes = 30 GB. On disk add the per-message overhead
      (headers, properties, queue index entries), so treat it as a floor.
    hint: Messages times bytes per message.
  - id: per-node
    prompt: >-
      The queues are classic, mirrored with `ha-mode: exactly`,
      `ha-params: 2`, and their leaders are spread evenly over 3 nodes. How
      much backlog data does each node hold?
    options:
    - {id: "20gb", label: "About 20 GB"}
    - {id: "10gb", label: "About 10 GB"}
    - {id: "30gb", label: "About 30 GB"}
    - {id: "60gb", label: "About 60 GB"}
    answer: "20gb"
    explanation: >-
      Two copies of 30 GB is 60 GB across the cluster; spread over 3 nodes,
      20 GB each. With `ha-mode: all` it would be 30 GB on every node.
    hint: Count the copies first, then divide by the nodes.
  - id: first-limit
    prompt: >-
      Each node is a VM with 16 GB of RAM (watermark 0.4) and a data disk with
      50 GB free. On 3.13, which limit does a growing classic queue backlog
      hit first?
    options:
    - {id: disk, label: "Disk: classic queues keep almost all of a backlog on disk, only a small batch in memory"}
    - {id: memory, label: "Memory: every queued message is kept in RAM until it is consumed"}
    - {id: fds, label: "File descriptors"}
    - {id: none, label: "Neither: the publishers are slowed down before any limit"}
    answer: disk
    explanation: >-
      Since 3.12, classic queues behave like the old *lazy* mode: messages
      go to disk and only a small batch near the head stays in memory. On
      the lab cluster, 100,000 persistent 1 KB messages in one queue showed
      1 message in RAM and about 110 KB of queue process memory. Size the disk
      for the backlog; memory matters for connections, channels, unacked
      messages and many queues.
  - id: minutes
    prompt: >-
      With `disk_free_limit = 5GB` and 50 GB free on each node, how long can
      consumers be down before the disk alarm blocks every publisher? (Same
      cluster: 50,000 msg/s, 1,000 bytes, two copies, three nodes.)
    options:
    - {id: "7", label: "About 7 minutes"}
    - {id: "22", label: "About 22 minutes"}
    - {id: "45", label: "About 45 minutes"}
    - {id: "25", label: "About 25 minutes"}
    answer: "22"
    explanation: >-
      Each node gains 50,000 × 1,000 × 2 ÷ 3 ≈ 33 MB/s. It has 50 − 5 = 45 GB
      before the alarm: 45,000 MB ÷ 33.3 MB/s ≈ 1,350 s, about 22 minutes. 7
      minutes forgets that the copies are spread over three nodes; 45 minutes
      forgets the second copy; 25 minutes forgets `disk_free_limit`.
    hint: Bytes per second arriving on one node, then the free space above the limit divided by that.
  - id: drain
    prompt: >-
      The consumers come back with 30,000,000 waiting. Together they can
      process 70,000 msg/s; publishers still send 50,000 msg/s. How long until
      the backlog is gone?
    options:
    - {id: "25", label: "About 25 minutes"}
    - {id: "7", label: "About 7 minutes"}
    - {id: "10", label: "About 10 minutes"}
    - {id: "60", label: "About an hour"}
    answer: "25"
    explanation: >-
      Only the spare capacity drains it: 70,000 − 50,000 = 20,000 msg/s.
      30,000,000 ÷ 20,000 = 1,500 s, 25 minutes. Consumers sized exactly for
      the normal rate never catch up; plan for headroom, and alert on the
      backlog's growth, not just its size.
---

Steady-state throughput is only half of capacity planning. The question an
incident actually asks is: **when consumers stop and publishers don't,
how long until the cluster trips an alarm—and once consumers recover, how
long until the backlog drains?**

```text
Queue depth
  ▲        /\  peak = R_pub × T_outage
  │       /  \
  │  +R_pub   \  -(R_cons - R_pub)
  │     /      \
  └────/────────\──────────────────▶ time
      outage    recovery (drain)
```

## Five-step outage sizing

You can work out your survival window and recovery time on the back of an
envelope before an outage ever happens:

1. **Backlog count:** `backlog = publish rate × outage duration`
2. **Raw payload bytes:** `bytes = backlog × average message size`.
   Treat this as a floor—on disk, headers, AMQP properties, and queue
   index entries add extra overhead.
3. **Per-node storage:** `bytes per node = bytes × copies ÷ nodes`,
   assuming leaders and mirrors are spread evenly. If placement is skewed,
   size for the **busiest** node.
4. **Time to the disk alarm:**
   `time to alarm = (free disk − disk_free_limit) ÷ node bytes/s`.
   When *any* node crosses its disk or memory limit, it raises an alarm
   and blocks **every publisher in the cluster**.
5. **Time to drain:**
   `time to drain = backlog ÷ (consumer capacity − publish rate)`.
   Only **spare consumer capacity** (`consumer capacity − publish rate`)
   drains the backlog while live traffic keeps arriving. Consumers sized
   exactly for normal traffic *never* catch up.

For example, at 10,000 msg/s of 1 KB messages (10 MB/s), a 10-minute
outage (600 s) builds 6,000,000 messages (6 GB). With 2 copies across 3
nodes, each node takes `6 GB × 2 ÷ 3 = 4 GB` (about 6.7 MB/s per node).
If consumers recover at 15,000 msg/s while publishers keep sending
10,000 msg/s, the 5,000 msg/s surplus drains those 6,000,000 messages in
1,200 s (20 minutes).

## Why disk runs out before RAM on 3.13

Since RabbitMQ 3.12, classic queues behave like the old *lazy* mode: they
page almost the entire backlog to disk and keep only a small batch near
the head in RAM. Size **disk** for outage backlogs; size **RAM** for
connections, channels, unacknowledged messages in flight, and queue
metadata.

> [!IMPORTANT]
> RabbitMQ's default `disk_free_limit` is just **50 MB**—far too small
> for production. Set it to at least **1× RAM** (this lab uses 1 GB) so a
> node always has room to flush memory safely when an alarm fires.

## What to alert on

Monitor `rabbitmq_queue_messages` and `rabbitmq_queue_messages_bytes`,
compare `rabbitmq_disk_space_available_bytes` against
`rabbitmq_disk_space_available_limit_bytes`, and alert on **backlog
growth rate** (time-to-full), not just static queue depth. Now work
through the production scenario below.
