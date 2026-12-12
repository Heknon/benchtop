---
title: Losing the leader
summary: Kill the node that leads billing's mirrored queue, and watch billing carry on.
kind: experiment
minutes: 10
concepts: [ha-policies, mirror-promotion]
assumes: [Mirroring with a policy]
tools: [victoriametrics:explore]
console:
  examples:
  - rabbitmqctl list_queues -p pipeline name pid slave_pids synchronised_slave_pids
experiment:
  hypothesis: Billing keeps processing orders when the node leading its queue is killed.
  steady_state:
    backend: victoriametrics
    query: sum(rate(pipeline_processed_total{role="billing"}[30s]))
    label: billing orders/s
    direction: below
    threshold: 10
    abort_at: 0.5
  baseline_s: 45
  inject:
    cluster: {node_kill: rmq2}
  duration_s: 60
  recovery_s: 75
quiz:
  questions:
  - id: outcome
    kind: outcome
    prompt: Did the hypothesis hold?
    options:
    - {id: held, label: "Yes, billing kept processing"}
    - {id: rejected, label: "No, billing's rate dropped below the limit"}
    - {id: aborted, label: The experiment was aborted}
    explanation: The mirror took over within seconds and billing's consumers reconnected to another node.
  - id: leader
    prompt: Where is billing's leader now? Run `rabbitmqctl list_queues -p pipeline name pid slave_pids` and pick what's true.
    options:
    - {id: mirror, label: "On the node that held billing's mirror before the kill"}
    - {id: rmq2, label: "Back on rmq2, now that it's running again"}
    - {id: random, label: On a random node chosen at promotion}
    answer: mirror
    explanation: The oldest synchronised mirror is promoted. When rmq2 comes back, it doesn't take the queue back; it gets a new mirror (and syncs it, since the policy says `automatic`).
  - id: lost
    prompt: Which messages could the kill have lost?
    options:
    - {id: inflight, label: "Only messages not yet confirmed to the publisher; everything confirmed was already on the mirror"}
    - {id: all, label: Everything in the queue on rmq2}
    - {id: none, label: "Nothing at all, ever"}
    - {id: acked, label: Messages the consumers had already acked}
    answer: inflight
    explanation: >-
      A publisher confirm for a mirrored queue arrives only after every
      mirror has the message. A publisher that waits for confirms and
      republishes on failure loses nothing; one that doesn't can lose what
      was in flight. Consumers also see redeliveries: unacked messages on the
      old leader are delivered again by the new one.
  - id: consumers
    prompt: What did billing's consumers on rmq1 and rmq3 (not rmq2) experience?
    options:
    - {id: cancel, label: "Their consumers were cancelled (or kept going if they asked for `x-cancel-on-ha-failover: false`) and unacked messages were redelivered"}
    - {id: nothing, label: Nothing; they were on other nodes}
    - {id: closed, label: Their connections were closed by the broker}
    answer: cancel
    explanation: A consumer can ask for a `basic.cancel` notification on failover so it re-consumes deliberately. Either way, expect redelivered messages after a failover and make the handler idempotent.
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_mirror_queue_slave.beam"
- "course/evidence/node_failure.mirror.out"
- "course/evidence/node_failure.plain.out"
---

When a mirrored queue's leader node crashes abruptly (like a VM crash or
`kill -9`), four things happen in sequence:

```text
  Before:   [ rmq2: leader ] --GM--> [ rmq1: mirror (synced) ]
  Crash:    [ rmq2: DEAD   ]         [ rmq1: PROMOTED LEADER ]
  Recovery: [ rmq2: mirror ] <--GM-- [ rmq1: stays leader    ]
```

1. **Promotion of the oldest synchronised mirror.** Surviving nodes detect the
   loss of the leader and promote the oldest synchronised mirror to take over
   as the new leader.
2. **Message guarantees (confirms vs in-flight).** For a mirrored queue, the
   leader sends a **publisher confirm** only *after* every mirror has accepted
   the message. Anything already confirmed to the publisher is safely on the
   promoted mirror; only messages still in flight (not yet confirmed) can be
   lost during a sudden crash.
3. **Consumer impact and redeliveries.** Consumers connected to the crashed
   node lose their TCP connection and reconnect to a surviving node. Consumers
   connected to *other* nodes keep their TCP connection, but by default
   RabbitMQ sends them a **consumer cancellation notification**
   (`basic.cancel`) on failover so they know leadership changed and can
   re-consume cleanly (clients can opt out with
   `x-cancel-on-ha-failover: false`). Either way, any messages that were
   delivered to consumers on the old leader but not yet acknowledged
   (`unacked`) are requeued and **redelivered** by the new leader—so consumer
   handlers must be idempotent.
4. **Sticky leadership on recovery.** When the crashed node starts back up, it
   does **not** take leadership back. The promoted node remains the leader, and
   the returning node spawns a fresh mirror (which automatically syncs if
   `ha-sync-mode: automatic` is set).

## Run the experiment

In the `pipeline` vhost, every queue is mirrored with `exactly 2` and
`ha-sync-mode: automatic`. `billing`'s leader starts on **`rmq2`**.

Before starting, inspect where `billing`'s leader and mirror live:

```sh
rabbitmqctl list_queues -p pipeline name pid slave_pids synchronised_slave_pids
```

Then press **Start experiment**:

1. **Baseline (45 s):** `billing` processes orders normally on `rmq2`.
2. **Fault (60 s):** the lab **kills `rmq2`** abruptly (no graceful shutdown).
   Watch `billing`'s rate on the chart and re-run `list_queues` to see which
   node became the new leader.
3. **Recovery (75 s):** `rmq2` restarts and rejoins. Re-run `list_queues` to
   see where `billing`'s leader sits now and how its mirror recovers.

> [!TIP]
> The chart's 30 s rate window smooths over brief dips. Open Explore and query
> `increase(pipeline_processed_total{role="billing"}[10s])` to see how short
> the actual failover gap was.
