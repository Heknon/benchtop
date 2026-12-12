---
title: Spreading connections over the nodes
summary: Where clients connect decides where classic queue leaders live and which node does the work.
kind: quiz
minutes: 6
sources:
- "metric:rabbitmq_connections"
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#queue_master_locator"
concepts: [connection-placement, leader-placement]
assumes: [Where leaders live]
quiz:
  questions:
  - id: first-node
    prompt: >-
      Every service is configured with the node list `rmq1, rmq2, rmq3` and
      connects to the first node that answers. Services declare their own
      queues at startup. What does the cluster look like after a week?
    options:
    - {id: hot, label: "Almost every connection is on rmq1, and so is almost every classic queue leader: rmq1 does most of the work"}
    - {id: even, label: "Connections and queues are spread evenly: the cluster balances them"}
    - {id: conns-only, label: "Connections are on rmq1, but queue leaders are spread evenly"}
    - {id: mirrors, label: "Connections are on rmq1; queue leaders follow whichever mirror synchronised first"}
    answer: hot
    explanation: >-
      The default `queue_master_locator` is `client-local`: a classic queue's
      leader goes on the node the declaring connection is on. A fixed node
      order puts every connection on rmq1, and with them every queue. Nothing
      in the cluster moves connections or leaders afterwards.
  - id: fix
    prompt: What spreads new connections evenly?
    options:
    - {id: shuffle, label: "Shuffle the node list in each client (or put a TCP load balancer or round-robin DNS in front), so each process starts at a different node"}
    - {id: bigger, label: "Give rmq1 a bigger VM"}
    - {id: policy, label: "Set an `ha-mode: all` policy"}
    - {id: prefetch, label: "Lower the consumers' prefetch"}
    answer: shuffle
    explanation: >-
      Placement happens when a connection opens, so the client (or something
      in front of it) has to choose. Shuffling is free; a load balancer also
      hides node addresses from applications. Mirroring changes where copies
      live, not where clients connect.
  - id: after-restart
    prompt: >-
      Connections go through a TCP load balancer and were even (≈ 300 per
      node). After a rolling restart of rmq1, then rmq2, then rmq3, the counts
      are about 450, 450 and 0. Why, and what fixes it?
    options:
    - {id: sticky, label: "Each restart moved its node's connections to the other nodes, and long-lived connections never move back. Recycle client instances gradually (or give connections a maximum age) to rebalance"}
    - {id: lb-broken, label: "The load balancer is broken; replace it"}
    - {id: rmq3-bad, label: "rmq3 refuses connections after a restart until someone runs `rabbitmqctl start_app`"}
    - {id: alarm, label: "rmq3 has a resource alarm"}
    answer: sticky
    explanation: >-
      A load balancer balances connections when they open. The node
      restarted last got its connections back only from clients that
      reconnected after it returned, which is none. Expect this after every
      rolling restart, and plan a gradual client recycle for afterwards.
      `rabbitmq_connections` per node shows it at a glance.
  - id: consumer-path
    prompt: >-
      A consumer connected to rmq2 reads from a classic queue whose leader is
      on rmq1, mirrored on rmq3. How do its messages travel?
    options:
    - {id: via-leader, label: "From the leader on rmq1 over the inter-node link to rmq2, then to the consumer. Mirrors never serve consumers"}
    - {id: mirror, label: "From the mirror on rmq3, the nearest copy"}
    - {id: local, label: "rmq2 keeps its own copy and delivers from it"}
    - {id: redirect, label: "The broker tells the client to reconnect to rmq1"}
    answer: via-leader
    explanation: >-
      Every operation on a classic queue, mirrored or not, goes through its
      leader. A consumer on another node adds a hop and inter-node traffic.
      At high rates, connect consumers to the node that leads their queue
      (the management API's `node` field on the queue tells you which).
  - id: locator
    prompt: >-
      A deploy tool declares all 200 queues from one connection to rmq1. How
      do you keep their leaders from all landing on rmq1, on 3.13 with
      classic mirrored queues?
    options:
    - {id: min-masters, label: "Set `queue_master_locator = min-masters` (or `x-queue-master-locator` per queue): each new queue's leader goes on the node with the fewest leaders"}
    - {id: lb, label: "Put the deploy tool behind a load balancer"}
    - {id: exactly, label: "Use `ha-mode: exactly` with `ha-params: 3`"}
    - {id: nothing, label: "Nothing needed: 3.13 rebalances leaders automatically every hour"}
    answer: min-masters
    explanation: >-
      `min-masters` balances new leaders regardless of where the declaring
      client is. For queues that already exist, `rabbitmq-queues
      rebalance classic` moves leaders. A load balancer would spread a
      single connection nowhere: it lands on one node.
---

On a RabbitMQ 3.x cluster with classic queues, *which node* a client
connects to determines far more than who owns its TCP socket—it decides
where queue leaders live, which node burns CPU, and how much inter-node
network traffic your cluster generates.

## Connections are pinned for life

An AMQP connection is a stateful TCP stream bound to one broker node for
its entire lifetime. Neither RabbitMQ nor a TCP load balancer can move an
already-open connection to another node. Placement happens **only when a
connection opens**.

That single fact creates two classic production traps:

1. **Fixed node lists pile onto node 1.** If every service is configured
   with `rmq1, rmq2, rmq3` and tries them in order, almost every client
   lands on `rmq1`. Shuffle the list in each client process, use
   round-robin DNS, or put a TCP load balancer in front so new connections
   spread across all nodes.
2. **Rolling restarts unbalance the cluster.** Imagine 300 connections per
   node behind a load balancer. When you restart `rmq1`, its clients
   reconnect to `rmq2` and `rmq3`. When you restart `rmq2`, its clients
   split across `rmq1` and `rmq3`. Finally, when you restart `rmq3`, all
   of its clients reconnect to `rmq1` and `rmq2`. When `rmq3` comes back
   up, it sits at **0 connections** while `rmq1` and `rmq2` hold ~450
   each—because long-lived connections never move back on their own. Plan
   a gradual client recycle (or a maximum connection age) after rolling
   restarts.

## Where classic queue leaders live

When a client declares a classic queue, RabbitMQ chooses its leader node
using `queue_master_locator`:

- **`client-local` (default):** places the leader on the node hosting the
  declaring connection. If every service connects to `rmq1` first, or if a
  single deploy script opens one connection and declares 200 queues, all
  200 leaders land on one node (even behind a load balancer, because one
  connection lands on one node).
- **`min-masters`:** places each new queue leader on the node with the
  fewest leaders, regardless of which node the declaring client is on.
  (You can set this cluster-wide or per queue via
  `x-queue-master-locator`.)
- **`random`:** picks a node at random.

To spread *existing* classic queue leaders after the fact, run
`rabbitmq-queues rebalance classic`.

## Every operation goes through the leader

Mirrors provide fault tolerance, **not** read scaling. Every publish,
delivery, and acknowledgement on a classic queue is processed by its
leader. If a consumer connects to a different node, RabbitMQ forwards
every message over the inter-node Erlang link:

```text
rmq1 (leader) ──inter-node──▶ rmq2 (conn) ──▶ consumer
   │
   └── replication ──▶ rmq3 (mirror, never serves reads)
```

At high throughput, that extra hop doubles internal network traffic and
adds latency. For hot queues, connecting consumers directly to the queue's
leader node (visible in the management API's `node` field) eliminates the
hop.

Watch `rabbitmq_connections` per node alongside leader counts
(`rabbitmqctl list_queues name pid` or the management UI's *Node* column).
Test your understanding with the scenarios below.
