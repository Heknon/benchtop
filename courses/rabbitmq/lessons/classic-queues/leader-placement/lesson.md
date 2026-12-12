---
title: Where leaders live
summary: Every order queue's leader is on rmq1. Spread them over the cluster without downtime.
kind: task
minutes: 8
concepts: [leader-placement, connection-placement]
assumes: [Mirroring with a policy]
workspace:
  type: vhost
  setup:
    policies:
    - {name: ha-orders, pattern: "^orders\\.", definition: {ha-mode: exactly, ha-params: 2, ha-sync-mode: automatic}}
    queues:
    - {name: orders.1, node: rabbit@rmq1}
    - {name: orders.2, node: rabbit@rmq1}
    - {name: orders.3, node: rabbit@rmq1}
    - {name: orders.4, node: rabbit@rmq1}
    - {name: orders.5, node: rabbit@rmq1}
    - {name: orders.6, node: rabbit@rmq1}
console:
  allow: [rebalance]
  examples:
  - rabbitmqctl list_queues -p $VHOST name pid slave_pids
  - rabbitmq-queues rebalance classic --vhost-pattern "^$VHOST$"
checks:
- id: spread
  type: spread
  title: No node leads more than half of the `orders.*` queues
  where: {name: "~^orders\\."}
  by: node
  max_share: 0.5
  hint: "`rabbitmq-queues rebalance classic --vhost-pattern \"^$VHOST$\"` moves leaders of mirrored classic queues to balance them."
- id: mirrored
  type: queue
  title: Every order queue still has a synchronised mirror
  where: {name: "~^orders\\.", mirror_count: 1, synced_mirror_count: 1}
  count: {min: 6}
- id: scoped
  type: console
  title: You rebalanced only your own vhost
  regex: "rebalance .*--vhost-pattern"
  hint: Without `--vhost-pattern`, rebalance moves leaders in every vhost on the cluster, someone else's included.
hints:
- "Leaders were all declared on rmq1. Mirrors don't spread load: every publish, delivery and ack for a queue goes through its leader."
- "`rabbitmq-queues rebalance classic` moves leaders onto the nodes with the fewest."
- "`rabbitmq-queues rebalance classic --vhost-pattern \"^$VHOST$\"`"
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_queue_location_min_masters.beam"
- "cmd:rabbitmq-queues rebalance"
---

Mirrors do **not** share active workload. Every publish, consumer delivery, and
acknowledgement for a mirrored classic queue passes through its **leader**;
mirrors only receive replicated copies. If one node holds most of your queue
leaders, that node burns CPU and network bandwidth while the other nodes sit
underutilised holding standby copies.

### How leaders end up skewed

Two everyday patterns concentrate leaders onto a single node:

1. **Declaration-time placement (`queue_leader_locator`).** By default, classic
   queues use `client-local`: a newly declared queue's leader is placed on
   whichever node the declaring client is connected to. If a service declares
   all its queues at startup over one connection (or through a sticky load
   balancer), **every** leader lands on that single node. Switching to
   `balanced` places each new queue on the node currently leading the fewest
   queues.
2. **Post-failover drift.** Remember that leadership is sticky: when a node
   crashes or restarts for patching, its leaders fail over to surviving nodes
   and stay there when the node returns. Over a few rolling restarts, leaders
   quietly pile up on whichever node restarted last.

```text
  Skewed (all declared on rmq1)    Balanced (after rebalance)
  =============================    ==========================
  rmq1: [L1 L2 L3 L4 L5 L6]        rmq1: [L1 L2]  + mirrors
  rmq2: [  mirrors only   ]        rmq2: [L3 L4]  + mirrors
  rmq3: [  mirrors only   ]        rmq3: [L5 L6]  + mirrors
```

### Controlling and rebalancing leaders

| Mechanism | Values / Command | Effect |
|---|---|---|
| `queue_leader_locator` (`rabbitmq.conf`), `x-queue-leader-locator` arg, or `queue-leader-locator` policy | `client-local` (default), `balanced` | Chooses where **new** queues' leaders are placed |
| `rabbitmq-queues rebalance classic` | `--vhost-pattern "<regex>"` | Moves **existing** mirrored classic queue leaders online without downtime |

Under the hood, `rabbitmq-queues rebalance classic` promotes a synchronised
mirror on a less-loaded node to become the new leader. **Always scope it with
`--vhost-pattern`** when working on a shared cluster: without that flag,
RabbitMQ rebalances queues in *every* vhost on the cluster.

## Try it

All six `orders.*` queues in your vhost currently have their leader on
**`rmq1`** (each mirrored with `exactly 2` and `automatic` sync).

1. Inspect the current leader placement:
   `rabbitmqctl list_queues -p $VHOST name pid slave_pids`
2. Rebalance **only your vhost** so no node leads more than half of the
   `orders.*` queues, while keeping a synchronised mirror for every queue.
3. Re-run `list_queues` to confirm the leaders are spread across the cluster.

> [!TIP]
> Spreading leaders balances broker CPU, but keep **client locality** in mind:
> a consumer connected to `rmq1` reading from a queue led by `rmq3` sends every
> message across the internal cluster link. For very high-throughput queues,
> connect clients directly to the queue's leader node when possible.
