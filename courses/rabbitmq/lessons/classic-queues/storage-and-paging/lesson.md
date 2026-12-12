---
title: Storage versions and paging
summary: Move two queues to the version 2 storage format without losing a message.
kind: task
minutes: 10
concepts: [cq-storage-version, lazy-queues, msg-store-index, policies]
assumes: [A queue lives on one node, Policies vs arguments]
workspace:
  type: vhost
  setup:
    queues:
    - {name: invoices}
    - {name: audit, arguments: {x-queue-version: 1}}
    publish:
    - {routing_key: invoices, count: 3000, body: "invoice {i}"}
    - {routing_key: audit, count: 2000, body: "audit {i}"}
console:
  examples:
  - rabbitmqctl list_queues -p $VHOST name arguments messages
  - rabbitmqctl list_policies -p $VHOST
checks:
- id: invoices-v2
  type: queue
  title: "`invoices` uses storage version 2 and still holds its 3000 messages"
  where: {name: invoices, storage_version: 2, messages: 3000}
  hint: A policy with `queue-version` converts a queue in place, as long as the queue wasn't declared with its own `x-queue-version`.
- id: policy
  type: policy
  title: A policy sets `queue-version` 2 for the vhost's queues
  where: {definition: {queue-version: 2}}
  applies_to: [invoices]
- id: audit-moved
  type: queue
  title: "The audit messages are in a version 2 queue named `audit.v2`: all 2000 of them"
  where: {name: audit.v2, storage_version: 2, messages: 2000}
  hint: >-
    `audit` was declared with `x-queue-version: 1`, and a queue's own
    argument beats any policy. You can't change an argument on an existing
    queue; move the messages to a new queue with a shovel.
hints:
- "`rabbitmqctl set_policy -p $VHOST --apply-to queues cqv2 '.*' '{\"queue-version\":2}'` converts every queue that doesn't pin its own version."
- "Check with `rabbitmqctl list_queues -p $VHOST name arguments messages`, then look at the queue's page in the management UI: *Features* shows the version."
- "A dynamic shovel moves messages: `rabbitmqctl set_parameter -p $VHOST shovel move-audit '{\"src-uri\":\"amqp:///$VHOST\",\"src-queue\":\"audit\",\"dest-uri\":\"amqp:///$VHOST\",\"dest-queue\":\"audit.v2\",\"src-delete-after\":\"queue-length\"}'`"
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_classic_queue_index_v2.beam"
- "target/plugins/rabbit-3.13.7/ebin/rabbit_classic_queue_store_v2.beam"
- "target/plugins/rabbit-3.13.7/ebin/rabbit_variable_queue.beam"
---

When a classic queue persists a message to disk, RabbitMQ splits storage into
two layers based on message size (controlled by `queue_index_embed_msgs_below`,
**4 KB** by default):

```text
  Message arrives at classic queue
         |
         +--> <= 4 KB: embedded directly in the Queue Index
         |             (one file per queue, no extra lookup)
         |
         +--> > 4 KB:  payload -> Node-wide Message Store
                       pointer -> Queue Index
```

- **Queue index (per queue):** tracks message order, delivery state, and acks,
  and embeds small payloads inline to save an extra disk write and lookup.
- **Message store (per node):** a shared append-only store for larger payloads.
  If a 50 KB message is fanned out to five queues on the same node, the payload
  is written once to the message store and each queue's index keeps a small
  pointer.

### Storage Version 1 vs Version 2

RabbitMQ 3.x supports two classic queue storage formats:

| Aspect | Version 1 (3.x default) | Version 2 (default in 4.0) |
|---|---|---|
| On-disk layout | Journal + segment files per queue | Single sequential store per queue |
| Memory & I/O | Higher RAM per message; more rewrites | Lower RAM footprint; less write amplification |
| Configured via | `x-queue-version` arg or `queue-version` policy | Same (`2`) |

Version 2 (`CQv2`) replaces the older journal/segment index with a sequential
per-queue store that uses noticeably less memory per message and recovers
faster on restart. In RabbitMQ 4.0, Version 1 is removed entirely.

### What happened to lazy queues?

Before RabbitMQ 3.12, classic queues tried to keep messages in RAM until memory
pressure forced them to page out, so operators set `x-queue-mode: lazy` to push
messages to disk immediately and keep RAM flat. Since **3.12**, *every* classic
queue pages messages to disk early and holds only a small working window in
memory. The `x-queue-mode: lazy` argument is now a no-op, though you will still
see it in older queue definitions.

### Policy vs queue argument precedence

You can upgrade existing queues to Version 2 in place by applying a policy
with `{"queue-version": 2}`—**unless** the queue was declared with an explicit
`x-queue-version` argument. A queue's own arguments are immutable and always
override policies. To migrate a pinned queue without losing messages, create a
new queue on Version 2 and move the messages across (for example, using a
dynamic shovel).

## Try it

Your vhost has two queues holding persistent messages:

- `invoices`: 3,000 messages, declared with no arguments.
- `audit`: 2,000 messages, declared with `x-queue-version: 1`.

Move both workloads onto storage Version 2 without losing a single message:

1. Inspect the queues first with
   `rabbitmqctl list_queues -p $VHOST name arguments messages`.
2. Apply a policy setting `queue-version` to `2` across the vhost, then check
   which queue converted in place (the Management UI's **Features** column
   shows `v2` once converted).
3. Move `audit`'s 2,000 messages into a new Version 2 queue named `audit.v2`.

> [!NOTE]
> This exact pattern—policy first, then shovel any argument-pinned queues—is
> the standard pre-upgrade procedure before moving a 3.x cluster to RabbitMQ
> 4.x, where Version 1 no longer exists.
