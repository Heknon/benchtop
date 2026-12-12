---
title: Network partitions and pause_minority
summary: Cut one node off from the others and watch it pause itself, then rejoin.
kind: experiment
minutes: 12
concepts: [partitions, net-ticktime]
assumes: [Forming a cluster, Losing the leader]
sources:
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#cluster_partition_handling"
- "deploy/rabbitmq/rabbitmq.conf"
tools: [victoriametrics:explore]
console:
  examples:
  - rabbitmqctl cluster_status
  - rabbitmq-diagnostics -q check_running
experiment:
  hypothesis: The order publisher keeps publishing when rmq3 is cut off from the other two nodes.
  steady_state:
    backend: victoriametrics
    query: sum(rate(pipeline_published_total[30s]))
    label: orders published/s
    direction: below
    threshold: 25
  baseline_s: 30
  inject:
    cluster: {node_disconnect: rmq3}
  duration_s: 110
  recovery_s: 70
quiz:
  questions:
  - id: outcome
    kind: outcome
    prompt: Did the hypothesis hold?
    options:
    - {id: held, label: "Yes, publishing carried on"}
    - {id: rejected, label: "No, publishing dropped below the limit"}
    - {id: aborted, label: The experiment was aborted}
    explanation: >-
      The publisher is connected to rmq1, which stayed in the majority, yet it
      published nothing for about a minute. It waits for a confirm on every
      message, and each order is routed to `shipping`, whose leader is on rmq3.
      A silent network closes no sockets, so rmq1 keeps waiting for rmq3 until
      Erlang distribution gives up on it (`net_ticktime`). Then the
      `shipping` mirror on the majority side is promoted and the confirms flow
      again. On a partition, a cluster that "stays up" still stalls its
      publishers for a net_ticktime.
  - id: what
    prompt: "What did rmq3 do once it noticed it could only see itself? (Its `cluster_status` during the fault, and `up` for rmq3 in Explore, tell you.)"
    options:
    - {id: paused, label: "It paused itself: stopped RabbitMQ and closed its client connections, but kept the Erlang VM running, checking for the others"}
    - {id: continued, label: It kept serving its clients as a cluster of one}
    - {id: crashed, label: It crashed and had to be restarted by hand}
    - {id: deleted, label: It deleted its queues}
    answer: paused
    explanation: "With `cluster_partition_handling = pause_minority`, a node that sees fewer than half the cluster stops itself. That prevents two halves both accepting writes (a split brain)."
  - id: when
    prompt: About how long after the cut did rmq3 pause?
    options:
    - {id: instant, label: Within a second or two}
    - {id: ticktime, label: "Tens of seconds: until Erlang distribution declared the others unreachable (`net_ticktime`, 60 s by default, gives 45 to 75 s)"}
    - {id: never, label: It never paused}
    answer: ticktime
    explanation: A silent network doesn't close sockets. The node only decides the others are gone after missing distribution ticks for net_ticktime. Lowering it detects faster and risks false partitions on a busy network.
  - id: after
    prompt: When the network came back, what did rmq3 need?
    options:
    - {id: nothing, label: Nothing; it rejoined by itself, and its mirrors came back empty and re-synchronised (automatic sync)}
    - {id: restart, label: A manual restart}
    - {id: reset, label: "`rabbitmqctl reset` and `join_cluster`"}
    answer: nothing
    explanation: "A paused node keeps probing and resumes when it sees the majority. Under `ignore` (the default!) or `autoheal` the story is different: with `ignore` both sides keep running and you must restart the losing side by hand, accepting its writes are lost."
---

In a RabbitMQ cluster, Erlang distribution forms a **full mesh**: every node
maintains a direct TCP connection to every other node. When a network fault
cuts one or more nodes off from the rest, the cluster is **partitioned**.

### How Erlang notices a silent cut: `net_ticktime`

A clean process crash or firewall `REJECT` closes the TCP socket immediately.
A *silent* network drop (a cut cable, frozen hypervisor, or `DROP` rule) does
not — the socket stays open and quiet. To detect silent failures, Erlang
exchanges periodic heartbeats ("ticks") across every inter-node link.

A peer is declared unreachable after missing ticks for **`net_ticktime`**
(60 seconds by default, which yields an actual detection window of **45 to 75
seconds** depending on where in the 4-tick cycle the cut happens). Lowering
`net_ticktime` detects partitions faster, but increases the risk of *false*
partitions during brief GC pauses or network congestion.

### Partition handling strategies

Once a partition is detected, RabbitMQ follows `cluster_partition_handling`:

| Strategy | Behaviour during a split | Recovery |
|---|---|---|
| `ignore` (default) | Both sides keep running independently (split brain) | Manual: you restart the losing side and discard its writes |
| `pause_minority` | Any node seeing fewer than half the cluster pauses itself | Automatic: paused node polls peers and rejoins when the link heals |
| `autoheal` | Both sides keep running during the split | Automatic on heal: the side with fewer clients restarts and discards its writes |

This lab — like most 3-node production clusters — runs **`pause_minority`**,
trading availability on the minority side for safety against split brain:

```text
  Majority (2 of 3)                  Minority (1 of 3)
  ┌──────┐    ┌──────┐        ╱      ┌──────────────────┐
  │ rmq1 │◄──►│ rmq2 │       ╱       │       rmq3       │
  └──────┘    └──────┘      ╱  cut   │ Erlang VM: UP    │
   Keeps serving           ╱         │ RabbitMQ: PAUSED │
   clients & queues                  └──────────────────┘
                                       Polls until healed
```

When a minority node pauses, it stops the RabbitMQ application and closes its
client connections, while keeping the Erlang VM alive to probe for the
majority. Once connectivity returns, it automatically starts back up and
resyncs its mirrors.

> [!WARNING]
> Never use `pause_minority` on a **2-node** cluster. In a 1-vs-1 split,
> neither node sees *strictly more* than half the cluster, so **both** nodes
> pause and your cluster goes completely offline.

## Run the experiment

When you press **Start experiment**, the lab will:

1. Record **30 s** of healthy baseline traffic.
2. Silently disconnect **`rmq3`** from the cluster network for **110 s**.
3. Reconnect `rmq3` and observe **70 s** of recovery.

Before you start, form your hypothesis: the order publisher is connected to
**`rmq1`** (which stays on the majority side), uses publisher confirms, and
routes orders to queues including `shipping` (whose leader is on `rmq3`).
Will publishing carry on uninterrupted while `rmq3` is cut off?

During the fault, use the console to run `rabbitmqctl cluster_status` and
`rabbitmq-diagnostics -q check_running` on both **`rmq1`** and **`rmq3`**,
and watch the publish rate and `up` metric in **Explore**.

