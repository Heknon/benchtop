---
title: A node that won't join
summary: A new VM fails to join the cluster with a vague error. Find out why and get it in.
kind: task
minutes: 10
sources:
- "cmd:rabbitmqctl join_cluster"
- "cmd:rabbitmq-diagnostics erlang_cookie_sources"
concepts: [clustering]
assumes: [Joining and leaving a cluster]
workspace:
  type: sandbox
  sandbox:
    nodes: 3
    cluster: false
    after_boot:
    - "sbx2 rabbitmqctl stop_app"
    - "sbx2 rabbitmqctl reset"
    - "sbx2 rabbitmqctl join_cluster rabbit@sbx1"
    - "sbx2 rabbitmqctl start_app"
    - "sbx3 rabbitmqctl eval \"erlang:set_cookie('rabbit@sbx1', 'vm-template-cookie'), erlang:set_cookie('rabbit@sbx2', 'vm-template-cookie').\""
console:
  nodes: [sbx1, sbx2, sbx3]
  examples:
  - rabbitmqctl cluster_status
  - rabbitmq-diagnostics check_port_connectivity
  - rabbitmq-diagnostics erlang_cookie_sources
  - lab restart sbx3
checks:
- id: tried
  type: console
  title: You saw the join fail before changing anything
  regex: "join_cluster"
  succeeded: false
  hint: "On sbx3: `rabbitmqctl stop_app`, then `rabbitmqctl join_cluster rabbit@sbx1`. Read the error."
- id: restarted
  type: console
  title: You restarted sbx3 so it picks up the right cookie
  regex: "lab (restart|stop|start) sbx3"
  hint: "A node reads its cookie when it starts. Here the lab keeps the right cookie file on every node, so `lab restart sbx3` is the same as fixing `/var/lib/rabbitmq/.erlang.cookie` and running `systemctl restart rabbitmq-server` on a VM."
- id: three
  type: node
  title: Every node sees a cluster of three
  where: {member_count: 3}
  hint: "After the restart: on sbx3 run `stop_app`, `reset`, `join_cluster rabbit@sbx1`, `start_app`."
- id: running
  type: node
  title: All three nodes are running
  where: {running: true}
  members: {min: 3}
  hint: "A node that joined but wasn't started shows as a member but not running: `rabbitmqctl start_app` on it."
hints:
- "`noconnection` when the CLI on the same machine works fine means the *nodes* can't authenticate to each other, or can't reach port 25672. `rabbitmq-diagnostics check_port_connectivity` rules out the network."
- "sbx3 was built from the old VM template, which baked in its own Erlang cookie. Nodes with different cookies refuse each other."
- "`lab restart sbx3`, then on sbx3: `rabbitmqctl stop_app`, `rabbitmqctl reset`, `rabbitmqctl join_cluster rabbit@sbx1`, `rabbitmqctl start_app`."
---

**#infra, 11:05**: *"New VM `rmq-sbx3` won't join. `join_cluster` just says
`noconnection`. Network team says the firewall is open."*

When one RabbitMQ node tries to contact another, three things have to succeed
in sequence before they can exchange a single cluster message:

```text
  sbx3 (joining)                sbx1 (cluster)
    │                             │
    ├─ 1. TCP 4369 (epmd) ───────►│ "Port for rabbit@sbx1?"
    │◄──────── port 25672 ────────┤
    ├─ 2. TCP 25672 (dist) ──────►│ Open inter-node socket
    ├─ 3. Cookie challenge ──────►│ Verify .erlang.cookie
    │◄─── REJECT (if mismatch) ───┤
```

If *either* the network drops the packet *or* the **Erlang cookie** does not
match, the joining side sees the exact same terse error: `noconnection` (or
`nodedown`). The truth is logged on the **receiving** node (`sbx1`), which
records:

```text
Connection attempt from node 'rabbit@sbx3' rejected.
Invalid challenge reply.
```

### Why cookies drift on VMs

The Erlang cookie is a plain-text shared secret stored in
`/var/lib/rabbitmq/.erlang.cookie`, owned by `rabbitmq` with mode `400`. The
Erlang VM reads it **once, at startup** — editing the file on disk does
nothing until the node is restarted.

Common ways a VM ends up with the wrong cookie:

- **Stale VM image or first-boot race**: a golden image baked in an old
  cookie, or RabbitMQ booted once before Ansible/Puppet wrote the shared
  cookie and generated a random one of its own.
- **Bad formatting or permissions**: the cookie was copied with a trailing
  newline or group-readable permissions, causing RabbitMQ to reject or
  regenerate it.
- **CLI vs. server mismatch**: running `rabbitmqctl` as a different OS user
  reads that user's `~/.erlang.cookie` instead of `/var/lib/rabbitmq/.erlang.cookie`.

### Separating network problems from cookie problems

Before blaming the firewall, run two quick checks:

- `rabbitmq-diagnostics check_port_connectivity` verifies that the node's
  listeners are reachable. If the network is open and `rabbitmqctl` works
  locally on both machines, yet `join_cluster` fails with `noconnection`, a
  cookie mismatch is the prime suspect.
- `rabbitmq-diagnostics erlang_cookie_sources` shows the exact cookie file
  the **CLI** is reading, its permissions, and its hash — essential when
  `rabbitmqctl` itself cannot talk to the local node.

## Try it

In your sandbox, `sbx1` and `sbx2` already form a 2-node cluster. `sbx3` was
provisioned from an old VM template with a different cookie in memory.

1. Switch to `sbx3` (or prefix commands with `@sbx3`), stop the RabbitMQ app,
   and try `rabbitmqctl join_cluster rabbit@sbx1` to observe the failure
   first-hand.
2. Restart `sbx3` with `lab restart sbx3` so the Erlang VM reloads the
   correct cookie file (in production, you would fix
   `/var/lib/rabbitmq/.erlang.cookie` and run
   `systemctl restart rabbitmq-server`).
3. Once `sbx3` is back up, complete the join (`stop_app`, `reset`,
   `join_cluster rabbit@sbx1`, `start_app`) and confirm all three nodes are
   running in one cluster.

> [!NOTE]
> `rabbitmq-diagnostics erlang_cookie_sources` tells you where the CLI gets
> its cookie — remember that a *running* node only reloads its cookie when
> its Erlang VM restarts.

