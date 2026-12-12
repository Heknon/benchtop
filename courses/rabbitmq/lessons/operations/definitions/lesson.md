---
title: Definitions backup and restore
summary: Export the topology, survive someone deleting part of it, and import it back.
kind: task
minutes: 10
sources:
- "cmd:rabbitmqadmin export"
- "cmd:rabbitmqctl export_definitions"
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#definitions.import_backend"
concepts: [definitions]
assumes: [Finding things with the CLI]
workspace:
  type: vhost
  setup:
    exchanges:
    - {name: orders, type: topic}
    queues:
    - {name: billing}
    - {name: shipping}
    bindings:
    - {source: orders, destination: billing, routing_key: "order.*"}
    - {source: orders, destination: shipping, routing_key: order.paid}
    policies:
    - {name: orders-cap, pattern: "^(billing|shipping)$", definition: {max-length: 100000}, apply_to: queues}
    publish:
    - {routing_key: billing, count: 50, body: "invoice"}
console:
  nodes: [rmq1]
  examples:
  - rabbitmqadmin -V $VHOST export /tmp/defs.json
  - rabbitmqadmin -V $VHOST import /tmp/defs.json
  - rabbitmqctl list_bindings -p $VHOST
checks:
- id: backup-first
  type: console
  title: You exported the definitions before anything was deleted
  regex: "rabbitmqadmin .*export"
  before: "delete exchange|clear_policy"
  hint: "`rabbitmqadmin -V $VHOST export /tmp/defs.json` writes this vhost's topology to a file on rmq1."
- id: accident
  type: console
  title: The cleanup script ran (exchange `orders` and policy `orders-cap` deleted)
  regex: "delete exchange name=orders"
  hint: "After the backup, run the two \"cleanup\" lines from the task: `rabbitmqadmin -V $VHOST delete exchange name=orders` and `rabbitmqctl clear_policy -p $VHOST orders-cap`."
- id: policy-gone
  type: console
  title: The policy was cleared too
  regex: "clear_policy .*orders-cap"
- id: exchange
  type: exchange
  title: "`orders` is back as a topic exchange"
  where: {name: orders, type: topic, durable: true}
  hint: "`rabbitmqadmin -V $VHOST import /tmp/defs.json` recreates everything in the file that's missing."
- id: billing-binding
  type: binding
  title: "`billing` is bound to `orders` with `order.*` again"
  where: {source: orders, destination: billing, routing_key: "order.*"}
- id: shipping-binding
  type: binding
  title: "`shipping` is bound to `orders` with `order.paid` again"
  where: {source: orders, destination: shipping, routing_key: order.paid}
- id: policy
  type: policy
  title: "The `orders-cap` policy is back"
  where: {name: orders-cap, definition: {max-length: 100000}}
- id: messages-kept
  type: queue
  title: "`billing` still holds its 50 messages"
  where: {name: billing, messages: 50}
  hint: Importing definitions doesn't touch queues that already exist, or their messages.
hints:
- "Export first: `rabbitmqadmin -V $VHOST export /tmp/defs.json`. Look at it: `rabbitmqctl` can't cat files, but the import will tell you what it read."
- "Deleting an exchange deletes its bindings too. `rabbitmqctl list_bindings -p $VHOST` shows only the default-exchange bindings after the cleanup."
- "`rabbitmqadmin -V $VHOST import /tmp/defs.json`. It only adds or updates; it never deletes anything."
---

Everything in RabbitMQ **except messages** — vhosts, users, permissions,
exchanges, queues, bindings, policies, and runtime parameters (shovels,
federation) — is called **definitions**. Exporting definitions serialises
your entire broker topology into a single human-readable JSON file that can
be version-controlled, diffed, or imported back into the same or another
cluster.

| Command | Scope |
|---|---|
| `rabbitmqctl export_definitions /path/defs.json` | Whole cluster (every vhost, users, permissions) via CLI |
| `rabbitmqctl import_definitions /path/defs.json` | Merge cluster-wide definitions from a file |
| `rabbitmqadmin export defs.json` | Whole cluster via the management HTTP API |
| `rabbitmqadmin -V <vhost> export defs.json` | One vhost only (exchanges, queues, bindings, policies, parameters) |
| `rabbitmqadmin -V <vhost> import defs.json` | Merge definitions into that single vhost |

### How definitions import actually behaves

Before relying on definitions in an incident, know four key properties:

- **Topology only — no messages.** Importing a queue definition recreates
  an *empty* queue. Protecting messages requires replication (quorum queues
  or mirrors) or a shovel, not a JSON backup.
- **Strictly additive and idempotent.** Import creates anything missing and
  updates policies/parameters, but **never deletes** objects absent from the
  file and **never touches messages** inside queues that already exist.
- **Full exports contain credentials.** User entries include salted password
  hashes. Treat cluster-wide exports like secrets, not public config files.
- **Boot-time import is a double-edged sword.** Setting
  `definitions.local.path` in `rabbitmq.conf` loads a JSON file whenever a
  node boots — great for bootstrapping fresh clusters, but a trap if the
  file goes stale and silently re-applies old policies after a restart.

> [!TIP]
> Schedule a nightly `rabbitmqctl export_definitions` on one cluster node
> and keep a rolling week of snapshots. It takes milliseconds and saves
> hours when someone accidentally deletes an exchange (which also wipes
> every binding attached to it).

## Try it

Your vhost `$VHOST` has a topic exchange `orders` bound to `billing` (which
holds 50 messages) and `shipping`, plus a policy `orders-cap`. A colleague
is about to run a "cleanup" that deletes the wrong objects.

1. **Back up first**: export `$VHOST`'s definitions to `/tmp/defs.json` on
   `rmq1`:
   ```sh
   rabbitmqadmin -V $VHOST export /tmp/defs.json
   ```
2. **Simulate the accident**: run the two destructive cleanup commands (and
   optionally run `rabbitmqctl list_bindings -p $VHOST` to see that deleting
   `orders` wiped its bindings too):
   ```sh
   rabbitmqadmin -V $VHOST delete exchange name=orders
   rabbitmqctl clear_policy -p $VHOST orders-cap
   ```
3. **Restore**: import `/tmp/defs.json` back into `$VHOST` and verify that
   `orders`, both bindings, `orders-cap`, and `billing`'s 50 messages are
   all intact.

