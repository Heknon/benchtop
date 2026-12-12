---
title: Draining a node for maintenance
summary: Before you restart a node, make sure no queue depends on it alone, move its clients away, restart, and bring it back.
kind: task
minutes: 15
sources:
- "cmd:rabbitmq-diagnostics check_if_node_is_mirror_sync_critical"
- "cmd:rabbitmq-upgrade drain"
- "cmd:rabbitmq-upgrade revive"
- "cmd:rabbitmqctl sync_queue"
concepts: [maintenance-mode, mirror-sync, rolling-restart]
assumes: [Health checks that tell the truth, Unsynchronised mirrors]
workspace:
  type: sandbox
  sandbox:
    nodes: 3
    cluster: true
    after_boot:
    - "sbx2 rabbitmqadmin declare queue name=orders durable=true"
    - "sbx2 rabbitmqadmin publish routing_key=orders payload=order-1 properties='{\"delivery_mode\":2}'"
    - "sbx2 rabbitmqadmin publish routing_key=orders payload=order-2 properties='{\"delivery_mode\":2}'"
    - "sbx1 rabbitmqctl set_policy --apply-to queues ha-two '^orders$' '{\"ha-mode\":\"exactly\",\"ha-params\":2,\"ha-sync-mode\":\"manual\"}'"
console:
  nodes: [sbx1, sbx2, sbx3]
  timeout: 90
  examples:
  - rabbitmq-diagnostics check_if_node_is_mirror_sync_critical
  - rabbitmqctl list_queues name pid slave_pids synchronised_slave_pids messages
  - rabbitmqctl sync_queue orders
  - rabbitmq-upgrade drain
  - lab restart sbx2
checks:
- id: safe
  type: console
  title: sbx2 passed the mirror-sync-critical check before you restarted it
  regex: "check_if_node_is_mirror_sync_critical"
  before: "lab (restart|stop|kill) sbx2"
  hint: >-
    Run `rabbitmq-diagnostics check_if_node_is_mirror_sync_critical` on
    sbx2. It fails while a queue led by sbx2 has no synchronised mirror,
    which means restarting sbx2 would lose that queue's messages.
- id: drained
  type: console
  title: You drained sbx2 before restarting it
  regex: "rabbitmq-upgrade .*drain"
  before: "lab (restart|stop|kill) sbx2"
  hint: "`rabbitmq-upgrade drain` on sbx2 closes its client connections, moves its queue leaders elsewhere and stops it accepting new clients."
- id: restarted
  type: console
  title: sbx2 was restarted
  regex: "lab (restart|stop) sbx2"
- id: not-drained
  type: node
  node: sbx2
  title: sbx2 is back in service (not in maintenance mode)
  where: {"maintenance.rabbit@sbx2": not under maintenance}
  hint: "If you drained sbx2 and didn't restart it, `rabbitmq-upgrade revive` on sbx2 puts it back in service."
- id: resynced
  type: console
  title: You synced `orders` again after the restart
  regex: "sync_queue orders"
  count: {min: 2}
  hint: >-
    After the restart, `orders` has a new mirror, and with manual sync it's
    empty again. Before the next node, `rabbitmqctl list_queues name pid
    slave_pids synchronised_slave_pids` and `rabbitmqctl sync_queue orders`.
- id: cluster
  type: node
  title: All three nodes are running in one cluster
  where: {running: true, member_count: 3}
  members: {min: 3}
hints:
- "On sbx2: `rabbitmq-diagnostics check_if_node_is_mirror_sync_critical`. Then `rabbitmqctl list_queues name pid slave_pids synchronised_slave_pids` shows why."
- "`ha-sync-mode` is `manual`, so the new mirror never copies the existing messages. `rabbitmqctl sync_queue orders` does it now (it blocks the queue while it syncs). Check again."
- "On sbx2: `rabbitmq-upgrade drain`, then `lab restart sbx2`. Once it's back, look at `orders` again: where's the leader now, and is its mirror synchronised?"
---

Restarting a RabbitMQ node — for OS patching, config changes, or upgrades —
is routine work, but rebooting blindly can drop messages or stall queues.
A zero-data-loss restart follows a strict four-stage lifecycle, **one node
at a time**:

```text
  1. Pre-flight check   check_if_node_is_mirror_sync_critical
         │              (sync any unsynced mirrors first)
         ▼
  2. Drain node         rabbitmq-upgrade drain
         │              (close clients, move leaders away)
         ▼
  3. Restart & verify   systemctl restart / lab restart
         │              (auto-revives on boot in 3.13)
         ▼
  4. Resync mirrors     list_queues + sync_queue
                        (before touching the next node!)
```

### Stage 1: Verify it is safe to stop

A classic mirrored queue survives its leader shutting down **only** if at
least one other mirror is **synchronised**. Under `ha-sync-mode: manual`, a
mirror that joined after messages were published starts empty — promoting it
loses those messages (or, with the default `ha-promote-on-shutdown:
when-synced`, the queue becomes unavailable until the old leader returns).

Always run the safety pre-check on the target node before touching it:

```text
$ rabbitmq-diagnostics check_if_node_is_mirror_sync_critical
Error:
There are classic mirrored queues without online synchronised mirrors
(queues that would potentially lose data if the target node is shut down)
```

(For quorum queues, the equivalent check is
`rabbitmq-diagnostics check_if_node_is_quorum_critical`.)

If it fails, inspect `rabbitmqctl list_queues name pid slave_pids
synchronised_slave_pids messages` to see which queue lacks a synced mirror,
then run `rabbitmqctl sync_queue <queue>`. Note that `sync_queue` blocks the
queue while copying its backlog, so avoid running it during peak traffic if
the queue is huge.

### Stage 2: Drain the node

Once the safety check passes, run `rabbitmq-upgrade drain` on the target
node. This puts it into **maintenance mode**:

- Stops listening for new client connections (so your load balancer pulls it
  out of rotation).
- Gracefully closes existing client connections so apps reconnect to the
  other nodes.
- Transfers queue leaders (mirrored classic, quorum, and stream) to peers.

`rabbitmqctl cluster_status` will list the node as `marked for maintenance`.
(If you change your mind and decide not to restart, `rabbitmq-upgrade revive`
takes it out of maintenance mode.)

### Stages 3 & 4: Restart, then resync before the next node

In 3.13, a node **clears its maintenance flag automatically when it boots**,
returning to service as soon as RabbitMQ starts. However, it comes back
holding **no leaders**, and any mirrors placed back onto it start **empty**.
With `ha-sync-mode: manual`, those mirrors stay unsynchronised until you
run `sync_queue` again — if you immediately moved on to restart the next
node without resyncing, you would put the queue at risk.

## Try it

Your 3-node 3.13 sandbox cluster has a mirrored queue `orders` (`ha-mode:
exactly`, `ha-params: 2`, `ha-sync-mode: manual`) with **2 messages**, led
by **`sbx2`**.

1. On `sbx2`, run `rabbitmq-diagnostics check_if_node_is_mirror_sync_critical`
   and inspect `orders` with `list_queues`.
2. Synchronise `orders` (`rabbitmqctl sync_queue orders`) and re-run the
   critical check to confirm `sbx2` is safe to stop.
3. Drain `sbx2` (`rabbitmq-upgrade drain`), then restart it (`lab restart sbx2`).
4. Once `sbx2` is back up, inspect `orders` again and run
   `rabbitmqctl sync_queue orders` a second time so the newly created mirror
   is synchronised and the next node could be restarted safely too.

