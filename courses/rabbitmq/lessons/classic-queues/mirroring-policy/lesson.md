---
title: Mirroring with a policy
summary: Mirror the order queues to one other node with a policy, and leave everything else alone.
kind: task
minutes: 8
concepts: [ha-policies, policies]
assumes: [A queue lives on one node, Policies vs arguments]
workspace:
  type: vhost
  setup:
    queues:
    - {name: orders.eu}
    - {name: orders.us}
    - {name: orders.apac}
    - {name: orders-archive}
    - {name: audit}
console:
  examples:
  - rabbitmqctl list_queues -p $VHOST name policy pid slave_pids synchronised_slave_pids
  - rabbitmqctl list_policies -p $VHOST
checks:
- id: policy
  type: policy
  title: "A policy mirrors `orders.eu`, `orders.us` and `orders.apac` to exactly two nodes, with automatic sync"
  where: {definition: {ha-mode: exactly, ha-params: 2, ha-sync-mode: automatic}}
  applies_to: [orders.eu, orders.us, orders.apac]
  hint: "`ha-mode` `exactly` with `ha-params` 2 means one leader and one mirror."
- id: untouched
  type: policy
  title: "`audit` and `orders-archive` are not mirrored"
  where: {definition: {ha-mode: exactly}}
  not_applies_to: [audit, orders-archive]
  hint: "A policy pattern is an unanchored regular expression: `orders` also matches `orders-archive`. Anchor it and include the dot: `^orders\\.`"
- id: mirrored
  type: queue
  title: Each order queue has one synchronised mirror
  where: {name: "~^orders\\.", mirror_count: 1, synced_mirror_count: 1}
  count: {min: 3}
  hint: The policy takes effect within a second or two. If it applies but there's no mirror, check `ha-params` is the number 2, not the string "2".
hints:
- "`rabbitmqctl set_policy -p $VHOST --apply-to queues <name> <pattern> <json>`"
- "The definition: `{\"ha-mode\":\"exactly\",\"ha-params\":2,\"ha-sync-mode\":\"automatic\"}`"
- "`rabbitmqctl set_policy -p $VHOST --apply-to queues ha-orders '^orders\\.' '{\"ha-mode\":\"exactly\",\"ha-params\":2,\"ha-sync-mode\":\"automatic\"}'`"
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_mirror_queue_mode_exactly.beam"
- "target/plugins/rabbit-3.13.7/ebin/rabbit_policy.beam"
- "cmd:rabbitmqctl set_policy"
---

A plain classic queue lives on one node: if that node goes down, the queue
goes down with it. In RabbitMQ 3.x, **classic queue mirroring** adds high
availability by pairing the queue's **leader** (called *master* in older docs
and `rabbitmqctl` columns) with one or more **mirrors** (*slaves*) on other
nodes.

Under the hood, the leader and its mirrors form a **Guaranteed Multicast (GM)
group**. Every queue operation—publishes, consumer deliveries, and
acknowledgements—goes through the **leader first**, which replicates each step
to its mirrors. Consumers never read directly from mirrors:

```text
  Clients (pub + consume)
            |
            v
     [ rmq1: leader ] --- GM replication ---> [ rmq2: mirror ]
                                                (standby copy)
     [ rmq3: no copy ]   (with ha-mode: exactly, ha-params: 2)
```

If the leader's node fails, the **oldest synchronised mirror** is promoted to
become the new leader.

### Configuring mirroring with policies

Mirroring is controlled **exclusively by policies**, never by queue arguments,
so you can add, adjust, or remove mirrors dynamically without recreating
queues:

| Key | Values | Meaning |
|---|---|---|
| `ha-mode` | `exactly`, `all`, `nodes` | How many copies, or which specific nodes |
| `ha-params` | integer (`exactly`) or node list (`nodes`) | `exactly` **includes the leader**: `2` = 1 leader + 1 mirror |
| `ha-sync-mode` | `manual` (default), `automatic` | Whether a newly joined mirror copies existing messages |
| `ha-promote-on-shutdown`, `ha-promote-on-failure` | `when-synced`, `always` | Whether an unsynchronised mirror may be promoted |

On a 3-node cluster, `exactly` with `ha-params: 2` (a JSON **number**, not the
string `"2"`) is the usual sweet spot: every queue survives any single-node
failure while paying for one replicated copy instead of two (`all` copies every
message twice without improving single-failure survival).

Watch out for **regular expression matching** in policy patterns. Patterns are
**unanchored** by default, and `.` matches any character:

- `orders` matches `orders.eu` *and* `orders-archive`.
- `^orders.` still matches `orders-archive` because `.` matches `-`.
- `^orders\.` anchors at the start and matches a literal dot.

## Try it

Your vhost contains five queues: `orders.eu`, `orders.us`, `orders.apac`,
`orders-archive`, and `audit`.

1. Create a policy (applied to `queues`) that mirrors only the three regional
   order queues (`orders.eu`, `orders.us`, `orders.apac`) to **exactly two
   nodes** with **automatic** synchronisation, leaving `orders-archive` and
   `audit` unmirrored.
2. Verify with
   `rabbitmqctl list_queues -p $VHOST name policy pid slave_pids synchronised_slave_pids`.
   Each regional queue should show your policy name, one PID in `slave_pids`,
   and that same PID in `synchronised_slave_pids`.

> [!NOTE]
> Classic queue mirroring is deprecated in 3.x and **removed in 4.0**,
> replaced by **quorum queues** (covered in the Operations track). Because
> existing 3.x clusters rely on it today, knowing how it works is essential.
