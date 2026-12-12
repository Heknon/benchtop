---
title: Health checks that tell the truth
summary: Two of three nodes are sick, and `ping` says all three are fine. Find the checks that notice.
kind: task
minutes: 12
sources:
- "target/sbin/rabbitmq-diagnostics"
- "cmd:rabbitmq-diagnostics check_local_alarms"
concepts: [health-checks, partitions, memory-watermark]
assumes: [Network partitions]
workspace:
  type: sandbox
  sandbox:
    nodes: 3
    config: |
      cluster_partition_handling = pause_minority
      net_ticktime = 10
    after_boot:
    - "sbx2 rabbitmqctl set_vm_memory_high_watermark absolute 50MB"
    - "lab disconnect sbx3"
console:
  nodes: [sbx1, sbx2, sbx3]
  examples:
  - rabbitmq-diagnostics ping
  - rabbitmq-diagnostics check_running
  - rabbitmq-diagnostics check_local_alarms
  - rabbitmq-diagnostics check_port_connectivity
checks:
- id: alarms-check
  type: console
  title: You ran a check that sees resource alarms
  regex: "check_local_alarms|check_alarms"
  succeeded: false
  hint: "`rabbitmq-diagnostics check_local_alarms` fails on a node with a memory or disk alarm."
- id: running-check
  type: console
  title: You ran a check that sees whether RabbitMQ itself is running
  regex: "check_running|is_running"
  succeeded: false
  hint: "`rabbitmq-diagnostics check_running` fails if the Erlang VM is up but the RabbitMQ application isn't, which is what a paused node looks like."
- id: no-alarms
  type: node
  title: No node has a resource alarm
  where: {alarms: []}
  hint: "sbx2's watermark was set to 50 MB, far below what any node uses. `rabbitmqctl set_vm_memory_high_watermark 0.4` on sbx2 puts it back."
- id: all-running
  type: node
  title: All three nodes are running RabbitMQ and see each other
  where: {running: true, member_count: 3}
  members: {min: 3}
  hint: "sbx3 lost its network and, under `pause_minority`, paused itself. Give it its network back (`lab connect sbx3`); it resumes on its own once it sees the majority."
hints:
- "Run `rabbitmq-diagnostics ping`, then `check_running`, then `check_local_alarms` on each node (switch nodes with the selector). Note which ones pass where."
- "sbx2: the alarm. sbx3: paused. `ping` passes on both, because it only asks whether the Erlang VM answers."
- "`rabbitmqctl set_vm_memory_high_watermark 0.4` on sbx2, then `lab connect sbx3`, and wait ~20 s."
---

**#infra, 02:40**: *"Load balancer health checks are green on all three
nodes, but publishers on two of them hang. What is the LB actually
checking?"*

The load balancer is running `rabbitmq-diagnostics ping`. That only proves
the **Erlang VM** is alive and responding — which stays true even when
RabbitMQ itself is paused by `pause_minority`, or when a memory alarm is
blocking every publisher on that node.

### Health checks in layers

Think of a RabbitMQ node as concentric layers; each diagnostic command tests
one layer deeper:

```text
  Layer 1: Erlang VM alive?        ─► ping
  Layer 2: RabbitMQ app running?   ─► check_running
  Layer 3: Local node healthy?     ─► check_local_alarms
                                      check_port_connectivity
                                      check_virtual_hosts
```

| Command | Fails when |
|---|---|
| `rabbitmq-diagnostics ping` | the Erlang VM does not respond at all |
| `rabbitmq-diagnostics check_running` | the RabbitMQ application is stopped (e.g. `stop_app` or paused by `pause_minority`) |
| `rabbitmq-diagnostics check_local_alarms` | *this* node has an active memory or disk alarm |
| `rabbitmq-diagnostics check_port_connectivity` | a configured listener (AMQP, management, etc.) refuses TCP connections |
| `rabbitmq-diagnostics check_virtual_hosts` | a vhost failed to start on this node |
| `rabbitmq-diagnostics check_if_node_is_mirror_sync_critical` | stopping this node would leave a mirrored queue with no synced copy (maintenance pre-check, **not** for LBs) |

### Liveness vs. readiness — and the cluster-wide trap

Choose the check to match the question you are asking:

- **Liveness** ("should the supervisor restart this process?"): `ping` or
  `check_running` — you do *not* want Kubernetes or systemd killing a node
  just because a memory alarm fired.
- **Readiness / Load Balancer** ("should we route new clients here?"):
  `check_running` combined with `check_local_alarms` (and
  `check_port_connectivity`).

> [!WARNING]
> Never use cluster-wide checks like `check_alarms` in a load balancer probe.
> Because `check_alarms` fails if *any* node in the cluster has an alarm, one
> unhealthy node will cause every node's probe to fail and pull the entire
> cluster out of rotation.

## Try it

Your 3-node sandbox cluster (`sbx1`, `sbx2`, `sbx3`) has two unhealthy nodes,
yet `ping` reports all three as healthy.

1. Run `rabbitmq-diagnostics ping`, `check_running`, and `check_local_alarms`
   across the nodes (using the node selector or `@sbx1` / `@sbx2` / `@sbx3`)
   to pinpoint which two nodes are sick and *why*.
2. Fix both problems: restore the misconfigured memory watermark on the
   alarmed node (`rabbitmqctl set_vm_memory_high_watermark 0.4`), and
   reconnect the partitioned node (`lab connect sbx3`), then wait ~20 s for
   it to resume.
3. Re-run the checks to confirm all three nodes are running with no alarms.

> [!TIP]
> Always enforce a timeout on health checks and treat a timeout as a failure.
> A VM stuck in a swap storm or hypervisor stall rarely returns a clean error
> — it simply stops answering.

