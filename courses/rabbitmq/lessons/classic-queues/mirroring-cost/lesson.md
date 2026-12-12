---
title: What mirroring costs
summary: Measure one queue's confirmed publish rate with no mirror, with exactly 2, and with all.
kind: experiment
minutes: 10
concepts: [mirroring-cost]
assumes: [Mirroring with a policy, Publisher confirms]
tools: [victoriametrics:explore]
experiment:
  hypothesis: A mirror costs the publisher some throughput, and every extra mirror costs more.
  steady_state:
    backend: victoriametrics
    query: sum(rate(rabbitmq_global_messages_confirmed_total[15s]))
    label: confirmed messages/s
  baseline_set:
    cluster:
      perf_test:
        seconds: 200
        args: [--uri, "amqp://guest:guest@rmq1:5672", -x, "2", -y, "2", -u, perf.cost, -s, "1000", -f, persistent, -c, "200", --auto-delete, "true"]
  baseline_s: 60
  inject:
    cluster:
      policy: {vhost: /, name: lab-cost, pattern: "^perf\\.cost$", definition: {ha-mode: exactly, ha-params: 2, ha-sync-mode: automatic}}
  steps:
  - at: 120
    set:
      cluster:
        policy: {vhost: /, name: lab-cost, pattern: "^perf\\.cost$", definition: {ha-mode: all, ha-sync-mode: automatic}}
  duration_s: 120
  recovery_s: 20
quiz:
  questions:
  - id: two
    kind: ratio
    prompt: "With `exactly 2` (one mirror), the confirmed rate was what fraction of the unmirrored rate?"
    numerator: [75, 115]
    denominator: [15, 55]
    options:
    - {id: same, label: "About the same (above 0.85)", min: 0.85}
    - {id: some, label: "Noticeably lower (0.35 to 0.85)", min: 0.35, max: 0.85}
    - {id: half, label: "A third or less (below 0.35)", max: 0.35}
    explanation: Every message is now sent to a second node and confirmed only when both have it.
    hint: Compare the first plateau with the second.
  - id: all
    kind: ratio
    prompt: "With `all` (two mirrors on this 3-node cluster), compared with `exactly 2`?"
    numerator: [135, 175]
    denominator: [75, 115]
    options:
    - {id: same, label: "About the same (above 0.9)", min: 0.9}
    - {id: lower, label: "Lower again (below 0.9)", max: 0.9}
    explanation: A third copy means more replication traffic and a confirm that waits for the slowest of three nodes.
    hint: Compare the second plateau with the third.
  - id: choose
    prompt: On your team's 3-node cluster, why is `exactly 2` usually better than `all`?
    options:
    - {id: same-safety, label: "Both survive one node failure; `all` pays for a second copy that only helps if two nodes fail at once, and a 3-node cluster with `pause_minority` stops then anyway"}
    - {id: faster, label: "`all` is faster because reads come from any mirror"}
    - {id: nosync, label: "`all` never needs to synchronise"}
    answer: same-safety
    explanation: Consumers never read from mirrors; all traffic goes through the leader. Extra mirrors add cost, not read capacity.
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_mirror_queue_master.beam"
- "course/evidence/node_failure.mirror.out"
---

High availability is not free. On an unmirrored queue, a persistent publish
with publisher confirms only needs the leader to enqueue and write the message
before sending `basic.ack` back to the publisher.

With mirroring enabled, every publish—and every consumer ack—must travel
through the **GM replication group**. Crucially, the leader does **not** send a
publisher confirm until **every** mirror has received and persisted the
message:

```text
  Publisher --publish--> [ Leader (rmq1) ]
                               |   ^
                   replicate   |   |  mirror ack
                               v   |
                         [ Mirror (rmq2) ]
                               |   ^
                 (if all)      v   |  waits for SLOWEST
                         [ Mirror (rmq3) ]
  Publisher <--confirm-- [ Leader (rmq1) ]
```

Each extra mirror adds four costs:

- **Extra network hops and bandwidth** across the internal cluster link for
  every publish and every consumer ack.
- **Extra disk writes** on each mirror node for persistent messages.
- **Higher confirm latency**, because the confirm waits for the **slowest**
  replica in the group.
- **Zero extra read capacity:** consumers still read exclusively from the
  leader, so adding mirrors never scales throughput.

### Why `exactly 2` usually beats `all` on a 3-node cluster

On a 3-node cluster, both `ha-mode: exactly` (`ha-params: 2`) and `ha-mode: all`
survive the loss of any single node. The third copy in `all` only helps if
**two nodes fail at the same time**—yet on a 3-node cluster configured with
`pause_minority` partition handling, losing two nodes leaves the last surviving
node in a minority, so it pauses itself anyway. In practice, `all` pays a
permanent throughput and latency tax for durability you rarely get to use.

## Run the experiment

Press **Start experiment** to run PerfTest continuously against a single queue
`perf.cost` on **`rmq1`** (2 publishers, 2 consumers, persistent 1 KB
messages, publisher confirms with up to 200 in flight) while the lab changes
only its mirroring policy:

| Phase | Time | Mirroring policy |
|---|---|---|
| 1 (Baseline) | 0–60 s | None (leader only) |
| 2 | 60–120 s | `ha-mode: exactly`, `ha-params: 2` (1 mirror) |
| 3 | 120–180 s | `ha-mode: all` (2 mirrors) |

Watch the chart (`confirmed messages/s`) and compare the three plateaus. The
first two quiz questions are graded directly against the ratios your run
measures.

> [!NOTE]
> Persistent messages trigger disk writes on every node holding a copy, and in
> this lab all three nodes share one host disk. On production VMs with
> dedicated disks, inter-node network latency and bandwidth are usually the
> dominant cost.
