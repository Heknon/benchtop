---
title: A rolling upgrade, 3.12 to 3.13
summary: Upgrade a cluster one node at a time without downtime, and enable the new feature flags only at the end.
kind: task
minutes: 20
sources:
- "cmd:rabbitmq-upgrade drain"
- "cmd:rabbitmqctl list_feature_flags"
- "cmd:rabbitmq-diagnostics check_if_node_is_mirror_sync_critical"
- "cmd:rabbitmqctl cluster_status"
concepts: [upgrade-path, feature-flags, maintenance-mode]
assumes: [Feature flags, Draining a node for maintenance]
workspace:
  type: sandbox
  sandbox:
    nodes: 3
    cluster: true
    images: [rabbitmq:3.13-management, rabbitmq:3.13-management, rabbitmq:3.12-management]
    advanced: |
      [{rabbit, [{forced_feature_flags_on_init, []}]}].
console:
  nodes: [sbx1, sbx2, sbx3]
  timeout: 90
  examples:
  - rabbitmqctl cluster_status
  - rabbitmqctl list_feature_flags name state stability
  - rabbitmq-diagnostics check_if_node_is_mirror_sync_critical
  - rabbitmq-upgrade drain
  - lab upgrade sbx3 rabbitmq:3.13-management
  - rabbitmqctl enable_feature_flag all
checks:
- id: looked
  type: console
  title: You checked versions and flags before changing anything
  regex: "cluster_status|server_version|list_feature_flags"
  before: "lab upgrade|enable_feature_flag|drain"
  hint: "`rabbitmqctl cluster_status` lists each node's RabbitMQ and Erlang version."
- id: drained
  type: console
  title: You drained sbx3 before upgrading it
  regex: "rabbitmq-upgrade .*drain"
  before: "lab upgrade sbx3"
  hint: "On sbx3: `rabbitmq-diagnostics check_if_node_is_mirror_sync_critical`, then `rabbitmq-upgrade drain`."
- id: flags-last
  type: console
  title: You enabled the new feature flags only after every node ran 3.13
  regex: "lab upgrade sbx3"
  before: "enable_feature_flag"
  hint: Enabling flags is one-way and only possible once every node supports them. Upgrade every node first.
- id: versions
  type: node
  title: Every node runs 3.13
  where: {version: "~^3\\.13\\."}
  hint: "`lab upgrade sbx3 rabbitmq:3.13-management` replaces sbx3's binaries and keeps its data directory, like a package upgrade on a VM."
- id: flags
  type: node
  title: Every stable feature flag is enabled
  where: {feature_flags_disabled: [khepri_db]}
  hint: "Once all nodes are on 3.13: `rabbitmqctl enable_feature_flag all`."
- id: cluster
  type: node
  title: All three nodes are running in one cluster
  where: {running: true, member_count: 3}
  members: {min: 3}
hints:
- "`rabbitmqctl cluster_status`: sbx1 and sbx2 are already on 3.13, sbx3 is still 3.12. `list_feature_flags name state` shows the 3.13 flags as `unavailable`: the cluster runs at 3.12 level while it's mixed."
- "On sbx3: check it's safe (`check_if_node_is_mirror_sync_critical`), `rabbitmq-upgrade drain`, then `lab upgrade sbx3 rabbitmq:3.13-management`. The upgraded node boots out of maintenance mode."
- "When `cluster_status` shows three 3.13 nodes: `rabbitmqctl enable_feature_flag all`."
---

A **rolling upgrade** replaces RabbitMQ one node at a time while the
remaining nodes keep serving clients. RabbitMQ supports rolling upgrades
between **adjacent minor versions** (`3.12 → 3.13`) and from the latest
`3.13.x` patch to `4.x`. You cannot skip minors in one jump: moving from
`3.11` to `3.13` requires a complete rolling upgrade to `3.12` (including
enabling its feature flags) first.

### How a mixed-version cluster behaves

While an upgrade is in progress, upgraded nodes run in compatibility mode so
they can still communicate with older peers:

```text
  Mixed cluster (upgrade in progress):
  ┌───────────┐   ┌───────────┐   ┌───────────┐
  │ sbx1 3.13 │◄─►│ sbx2 3.13 │◄─►│ sbx3 3.12 │
  └───────────┘   └───────────┘   └───────────┘
   3.13 flags: UNAVAILABLE (cluster runs at 3.12 level)
```

In this mixed state, `rabbitmqctl list_feature_flags` reports the new 3.13
flags as `unavailable`, and `rabbitmqctl enable_feature_flag all` will fail.
Only once **every** node is running 3.13 do those flags become `disabled`
and ready to enable.

### Pre-upgrade checklist

Before upgrading the first node in production:

- **Enable all prior feature flags**: 3.13 refuses to boot if any 3.12-era
  stable flags are still disabled.
- **Align Erlang versions**: upgrade Erlang to a release supported by *both*
  the old and new RabbitMQ versions first (as its own rolling restart).
- **Export definitions**: take a JSON snapshot of the topology as a safety
  net.
- **Plan node order**: each `drain` pushes queue leaders onto the remaining
  nodes, so expect leader traffic to shift as you work through the cluster.

### The per-node upgrade loop

Each node follows the exact drain-and-restart routine, with the package
upgrade in the middle:

```sh
# Repeat on one node at a time:
rabbitmq-diagnostics check_if_node_is_mirror_sync_critical  # (or _quorum_critical)
rabbitmq-upgrade drain
apt-get install rabbitmq-server=3.13.7-1                    # or yum / new VM image
systemctl restart rabbitmq-server                           # clears maintenance mode
rabbitmq-diagnostics check_running && rabbitmq-diagnostics check_local_alarms
# Wait for mirrors / quorum replicas to catch up before the next node

# Finally, once EVERY node is on 3.13 and healthy:
rabbitmqctl enable_feature_flag all
```

## Try it

Your sandbox cluster is two-thirds upgraded: **`sbx1`** and **`sbx2`**
already run 3.13, while **`sbx3`** is still on 3.12.

1. Inspect the cluster's current versions and flags first
   (`rabbitmqctl cluster_status` and
   `rabbitmqctl list_feature_flags name state stability`).
2. On **`sbx3`**, run `rabbitmq-diagnostics check_if_node_is_mirror_sync_critical`
   and then `rabbitmq-upgrade drain`.
3. Upgrade `sbx3` with `lab upgrade sbx3 rabbitmq:3.13-management` (this
   replaces its binaries while preserving its data directory, just like an
   OS package upgrade) and wait for it to rejoin.
4. Once `cluster_status` shows all three nodes running 3.13, enable the new
   stable flags with `rabbitmqctl enable_feature_flag all`.

