---
title: Forming a cluster
summary: Three standalone nodes, one cluster. Join them by hand, the way a VM rollout does.
kind: task
minutes: 10
concepts: [clustering, cluster-metadata]
assumes: [A queue lives on one node]
workspace:
  type: sandbox
  sandbox: {nodes: 3, cluster: false}
console:
  nodes: [sbx1, sbx2, sbx3]
  examples:
  - rabbitmqctl cluster_status
  - rabbitmqctl stop_app
  - rabbitmqctl reset
  - rabbitmqctl join_cluster rabbit@sbx1
  - rabbitmqctl start_app
checks:
- id: looked
  type: console
  title: You looked at a node's cluster status first
  regex: "cluster_status"
  before: join_cluster
  hint: "`rabbitmqctl cluster_status` on any node shows what it thinks the cluster is."
- id: three
  type: node
  title: Every node sees a cluster of three
  where: {member_count: 3}
  hint: On sbx2 and sbx3, run `stop_app`, `reset`, `join_cluster rabbit@sbx1`, `start_app`.
- id: running
  type: node
  title: All three nodes are running
  where: {running: true}
  members: {min: 3}
  hint: A node that has joined but not been started again shows as a member but not running. Run `rabbitmqctl start_app` on it.
hints:
- "Pick the node with the console's node selector, or put `@sbx2` in front of a command."
- "`join_cluster` refuses to run while the app is running: `stop_app` first. `reset` wipes the node's own data so it can take the cluster's."
- "On sbx2, then on sbx3: `rabbitmqctl stop_app`, `rabbitmqctl reset`, `rabbitmqctl join_cluster rabbit@sbx1`, `rabbitmqctl start_app`."
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_peer_discovery_classic_config.beam"
- "cmd:rabbitmqctl join_cluster"
---

A RabbitMQ **cluster** is a group of Erlang nodes that behave as one logical
broker. Every node in the cluster holds a complete copy of the cluster's
**metadata** — users, vhosts, permissions, exchanges, bindings, policies, and
queue definitions — so a client can connect to *any* node and see the same
topology. Classic queue **messages**, however, are not replicated across the
cluster; each classic queue still lives on a single home node.

Under the hood, nodes communicate over **Erlang distribution** (TCP port
`25672` by default), using **EPMD** (the Erlang Port Mapper Daemon, port
`4369`) to resolve node names like `rabbit@sbx1` to their distribution ports.
Before two nodes will talk, they authenticate using a shared secret called
the **Erlang cookie**, stored in `/var/lib/rabbitmq/.erlang.cookie`. If two
nodes do not have the exact same cookie, they refuse to connect.

On VMs, clusters are formed in one of two ways:

- **Automatic peer discovery** in `rabbitmq.conf` (`classic_config` with a
  static list of node names, or dynamic backends like DNS, AWS, Consul, or
  etcd): each fresh node discovers its peers and joins on first boot.
- **Manual joining** (or configuration management like Ansible/Chef running
  the same steps): boot every node standalone, then join each follower to an
  existing seed node.

Joining a running node by hand takes four commands, and the order matters:

```text
  Standalone node (sbx2)
    │
    ├─ 1. stop_app      Stop RabbitMQ; keep Erlang VM up
    ├─ 2. reset         Wipe local Mnesia metadata/queues
    ├─ 3. join_cluster  Fetch schema from rabbit@sbx1
    └─ 4. start_app     Start RabbitMQ as a member
```

```sh
rabbitmqctl stop_app                  # stop the broker, keep the Erlang VM up
rabbitmqctl reset                     # wipe this node's standalone metadata
rabbitmqctl join_cluster rabbit@sbx1  # attach to the cluster via sbx1
rabbitmqctl start_app                 # start RabbitMQ with the cluster's state
```

Why four steps instead of one? `join_cluster` needs the Erlang VM running so
it can talk to `rabbit@sbx1`, yet it refuses to run while the RabbitMQ
application is actively serving traffic — hence `stop_app` (not `stop`, which
would kill the Erlang VM itself). Next, `reset` erases the node's own
standalone database so it can cleanly adopt the cluster's metadata without
conflicts. Finally, `start_app` boots RabbitMQ back up; until you run it, the
node appears as a cluster member but is **not** in the running list.

> [!CAUTION]
> `rabbitmqctl reset` permanently destroys all queues and messages on that
> node. Only run it on a fresh or already-drained node — never on a node that
> holds messages you still need.

## Try it

Your sandbox starts with **three standalone nodes** (`sbx1`, `sbx2`, and
`sbx3`) that already share the same Erlang cookie.

1. Inspect the initial cluster view first by running `rabbitmqctl cluster_status`
   on any node.
2. Join `sbx2` and `sbx3` to `rabbit@sbx1` using the four-step sequence above
   (pick the target node with the console's node selector, or prefix commands
   with `@sbx2` / `@sbx3`).
3. Verify with `rabbitmqctl cluster_status` that all three nodes appear under
   both **Disk Nodes** and **Running Nodes**.

The sandbox is throwaway — if you get stuck or break something, press
**Reset** to get three fresh nodes.

