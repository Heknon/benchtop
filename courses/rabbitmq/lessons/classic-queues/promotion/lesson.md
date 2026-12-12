---
title: When the queue refuses to fail over
summary: Stop the leader of a queue whose mirror is behind, and see why RabbitMQ won't promote it.
kind: experiment
minutes: 12
concepts: [mirror-promotion, mirror-sync, maintenance-mode]
assumes: [Unsynchronised mirrors, Losing the leader]
tools: [victoriametrics:explore]
console:
  examples:
  - rabbitmqctl list_queues -p pipeline name state messages slave_pids synchronised_slave_pids
experiment:
  hypothesis: Billing keeps processing when its leader's node is stopped for maintenance.
  steady_state:
    backend: victoriametrics
    query: sum(rate(pipeline_processed_total{role="billing"}[20s]))
    label: billing orders/s
    direction: below
    threshold: 3
  baseline_set:
    orders: {ha_pattern: "^(shipping|email|reporting)$"}
    billing: {slow_ms: 200}
  steps:
  - at: 30
    set:
      cluster:
        policy: {vhost: pipeline, name: billing-ha, pattern: "^billing$", priority: 1, definition: {ha-mode: exactly, ha-params: 2, ha-sync-mode: manual, dead-letter-exchange: orders.dlx}}
  baseline_s: 60
  inject:
    cluster: {node_stop: rmq2}
  duration_s: 60
  recovery_s: 60
quiz:
  questions:
  - id: outcome
    kind: outcome
    prompt: Did the hypothesis hold?
    options:
    - {id: held, label: "Yes, billing kept processing"}
    - {id: rejected, label: "No, billing stopped"}
    - {id: aborted, label: The experiment was aborted}
    explanation: Billing stopped for as long as rmq2 was down, even though its queue had a mirror.
  - id: why
    prompt: Why wasn't billing's mirror promoted?
    options:
    - {id: unsynced, label: "The mirror was unsynchronised, and with the default `ha-promote-on-shutdown: when-synced`, a cleanly stopped leader is not replaced by a mirror that's missing messages"}
    - {id: nomirror, label: Billing had no mirror}
    - {id: slow, label: Promotion takes longer than a minute}
    - {id: quorum, label: The cluster lost quorum}
    answer: unsynced
    explanation: >-
      The policy added a mirror while billing had a backlog, so the mirror
      lacked those messages. On a **clean stop**, RabbitMQ prefers
      unavailability to message loss: the queue goes down until its leader
      returns. On a **crash** the default for `ha-promote-on-failure` is
      `always`: the mirror would be promoted and the missing messages lost.
  - id: always
    prompt: "What would `ha-promote-on-shutdown: always` have done here?"
    options:
    - {id: lose, label: "Promoted the mirror at once; billing keeps going, and the messages the mirror lacked are lost"}
    - {id: same, label: Nothing different}
    - {id: sync, label: Synchronised the mirror first, then promoted it}
    answer: lose
    explanation: Availability or no message loss; for an unsynchronised mirror you can't have both.
  - id: runbook
    prompt: Before stopping a node for patching, what should the runbook do?
    options:
    - {id: check, label: "Check every mirrored queue with a leader on that node is synchronised (sync them if not), or drain the node with `rabbitmq-upgrade drain`, which moves leaders away first"}
    - {id: nothing, label: "Nothing: mirrors handle it"}
    - {id: purge, label: Purge the queues on that node}
    answer: check
    explanation: "`rabbitmq-upgrade drain` puts the node in maintenance mode: it transfers classic mirrored queue leaders to synchronised mirrors on other nodes and closes client connections, so clients reconnect elsewhere before the stop."
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_mirror_queue_misc.beam"
- "course/evidence/unsynced_promotion.py"
---

In the failover experiment, killing the leader went smoothly because its mirror
was **synchronised**. What happens when a leader disappears and its only
remaining mirror is **unsynchronised**?

RabbitMQ faces an unavoidable trade-off—you cannot have both availability and
zero message loss:

- **Promote the unsynchronised mirror (`always`):** the queue stays available
  immediately, but every message the mirror was missing is **permanently
  lost**.
- **Refuse to promote (`when-synced`):** no messages are lost (they remain safe
  on the original leader's disk), but the queue goes **unavailable** until the
  original leader comes back online.

Two policy keys let you make this choice separately for planned shutdowns vs
sudden crashes:

| Policy key | Applies to | Default | Behaviour when mirror is unsynced |
|---|---|---|---|
| `ha-promote-on-shutdown` | Graceful node stop (patching, restart) | **`when-synced`** | Refuses promotion; waits for leader to return |
| `ha-promote-on-failure` | Uncontrolled crash / node death | **`always`** | Promotes mirror; keeps queue up, loses missing messages |

The defaults reflect a sensible bet: on a **clean shutdown**, the stopped node
will probably be back in a few minutes with its disk intact, so RabbitMQ
protects your data. On an **uncontrolled crash**, the node might be gone for
hours, so RabbitMQ prioritizes availability.

### Preparing a node for maintenance

Because of `ha-promote-on-shutdown: when-synced`, simply stopping a node for
patching can take mirrored queues offline if their mirrors aren't synced.
Before stopping a node, a safe runbook either:

1. Checks `list_queues ... synchronised_slave_pids` and syncs any behind
   mirrors led by that node, **or**
2. Runs `rabbitmq-upgrade drain` to put the node into **maintenance mode**,
   which transfers mirrored leaders to synchronised mirrors on other nodes and
   closes client connections so apps reconnect elsewhere before shutdown.

## Run the experiment

Press **Start experiment** to test the hypothesis against a real maintenance
stop:

1. **0–30 s:** the lab disables normal mirroring on `billing` and slows its
   consumers so a backlog builds up.
2. **At 30 s:** a policy mirrors `billing` to a second node with
   `ha-sync-mode: manual`—so the new mirror joins **empty** and falls behind
   the backlog.
3. **At 60 s (Fault, 60 s):** the lab **stops `rmq2` cleanly** (just like a
   patching restart).
4. **At 120 s (Recovery, 60 s):** `rmq2` starts back up.

During the fault, inspect `billing` in the console:

```sh
rabbitmqctl list_queues -p pipeline name state messages slave_pids synchronised_slave_pids
```

Watch `billing`'s `state` and processing rate on the chart, then answer the
quiz.

> [!NOTE]
> This is one of the most common surprises in a 3.x maintenance window: the
> dashboard shows "mirrored queues", a node is stopped cleanly for 5 minutes
> of patching, and a critical queue goes offline for those exact 5 minutes.
