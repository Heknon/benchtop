---
title: What the cluster shares
summary: Which things exist on every node, and which live on exactly one.
kind: quiz
minutes: 5
sources:
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#mnesia_table_loading_retry_timeout"
- "cmd:rabbitmqctl cluster_status"
concepts: [cluster-metadata]
assumes: [A queue lives on one node, Joining and leaving a cluster]
quiz:
  questions:
  - id: metadata
    prompt: Someone runs `rabbitmqctl add_user reports s3cret` on rmq2. Where can `reports` log in?
    options:
    - {id: all, label: "On every node: users, vhosts, permissions, exchanges, bindings, policies and queue definitions are cluster metadata, stored on every node"}
    - {id: rmq2, label: Only on rmq2, until the change is copied}
    - {id: disk, label: On the disk nodes only}
    answer: all
    explanation: Metadata changes are transactions applied on every running node (Mnesia in 3.x). A user added anywhere exists everywhere.
  - id: messages
    prompt: A durable classic queue `invoices` on rmq3 (no mirroring policy) holds 10,000 persistent messages. Where are they stored?
    options:
    - {id: home, label: "Only on rmq3's disk"}
    - {id: all, label: On every node's disk}
    - {id: two, label: On rmq3 and one other node}
    answer: home
    explanation: Messages are not metadata. Without mirroring (or a quorum queue), a queue's messages live on its home node and nowhere else.
  - id: down-node-delete
    prompt: "rmq3 is down. Someone deletes the exchange `orders` from rmq1. What happens when rmq3 comes back?"
    options:
    - {id: sync, label: "rmq3 syncs metadata from the running nodes on boot; `orders` is gone there too"}
    - {id: conflict, label: "rmq3 still has `orders`, and the cluster now disagrees"}
    - {id: refuse, label: rmq3 refuses to start until someone resolves it}
    answer: sync
    explanation: >-
      A restarting node loads metadata from the nodes that kept running
      (it waits for them, up to `mnesia_table_loading_retry_timeout` ×
      retries). That's why you should start the **last node that stopped**
      first after a full-cluster shutdown: it has the newest metadata.
  - id: last-stopped
    prompt: You stopped all three nodes for maintenance in the order rmq1, rmq2, rmq3. You start rmq1 first and it waits, then fails to boot after a few minutes. Why?
    options:
    - {id: last, label: "rmq1 stopped first, so it waits for a peer with newer metadata (rmq2 or rmq3) to come up; start rmq3 (the last to stop) first, or start them all together"}
    - {id: cookie, label: The Erlang cookie changed during maintenance}
    - {id: disk, label: rmq1's disk is full}
    answer: last
    explanation: "Starting all nodes at about the same time works too. Forcing a node up alone (`rabbitmqctl force_boot`) is the last resort: it may discard newer metadata."
  - id: mgmt
    prompt: "The management UI on rmq1 shows message rates for a queue on rmq3. Where do those numbers come from?"
    options:
    - {id: agg, label: "Each node collects stats for its own objects; the UI node asks the others and aggregates the answers"}
    - {id: central, label: A central statistics database on the first node of the cluster}
    - {id: replicated, label: Stats are replicated to every node like metadata}
    answer: agg
    explanation: "Since 3.6.7 stats are kept on the node that owns the object and queried on demand. A node that is slow or partitioned makes the UI slow or incomplete, not the queue."
---

A RabbitMQ cluster splits state into two clean categories: **cluster
metadata**, which is replicated to every node, and **runtime/queue data**,
which lives on a single node unless you explicitly enable replication.
Internalising this boundary answers most "where did that go?" incidents on
sight.

```text
  ┌─────────────────────────┐   ┌─────────────────────────┐
  │          rmq1           │   │          rmq2           │
  │  [Metadata: Mnesia/     │◄═►│  [Metadata: Mnesia/     │
  │   Khepri — ALL nodes]   │   │   Khepri — ALL nodes]   │
  │  ─────────────────────  │   │  ─────────────────────  │
  │  Local: classic queues, │   │  Local: classic queues, │
  │  connections, stats,    │   │  connections, stats,    │
  │  config files           │   │  config files           │
  └─────────────────────────┘   └─────────────────────────┘
```

| Shared by every node (metadata) | Local to one node (unless replicated) |
|---|---|
| vhosts, users, permissions | a classic queue's Erlang process and stored messages |
| exchanges, bindings | client connections and channels (on the node they connected to) |
| queue *definitions* (name, arguments, home node) | management statistics for objects owned by this node |
| policies, runtime parameters (shovels, federation) | `rabbitmq.conf`, `advanced.config`, `enabled_plugins`, and logs |

### Metadata vs. messages

In RabbitMQ 3.13, cluster metadata lives in **Mnesia**, a distributed
database built into the Erlang runtime. When you create a user, declare an
exchange, or delete a policy on *any* node, Mnesia applies the transaction
across every running node immediately. (In 4.x, RabbitMQ introduces
**Khepri**, a Raft-based metadata store that replaces Mnesia's partition
quirks.)

Messages are *not* metadata. Even if a classic queue is durable and holds
persistent messages, those messages are written only to the disk of the
queue's **home node**. Messages are replicated to other nodes only when you
opt in — via a classic mirroring policy in 3.x, or by declaring a **quorum
queue**.

Configuration files (`rabbitmq.conf`, `advanced.config`, `enabled_plugins`)
are never replicated either. Keeping them consistent across VMs is your
configuration management's responsibility, not RabbitMQ's.

### Offline nodes and full-cluster restart order

If a node is down while metadata changes happen, it catches up automatically
when it restarts by loading the latest Mnesia tables from a running peer
(waiting up to `mnesia_table_loading_retry_timeout` × retries).

This creates an important rule for **full-cluster shutdowns**: if you stop
nodes in order `rmq1` → `rmq2` → `rmq3`, then `rmq3` was the last node
running and holds the newest metadata. If you try to boot `rmq1` alone first,
it knows peers outlived it and will wait for `rmq2` or `rmq3` to appear
before timing out. Always start the **last node to stop** first (or start
all nodes together). `rabbitmqctl force_boot` overrides this wait, but only
as a last resort — it can discard metadata changes made after that node
stopped.

### Decentralized management statistics

Since RabbitMQ 3.6.7, there is no central statistics database. Each node
tracks rates and metrics for its own local queues, connections, and channels.
When you open the management UI on `rmq1`, `rmq1` queries the other nodes on
demand and aggregates their responses. That is why a single slow or
partitioned node can make the management UI sluggish or incomplete without
necessarily affecting queues on healthy nodes.

## Check your understanding

Answer the five questions below to lock in what is replicated and what is
not. You can run `rabbitmqctl cluster_status` in the console if you want to
inspect the live cluster as you go.

