---
title: Migrating a mirrored queue to a quorum queue
summary: Move a live classic mirrored queue to a quorum queue without losing or duplicating a message.
kind: task
minutes: 15
sources:
- "cmd:rabbitmqctl set_parameter shovel"
- "cmd:rabbitmqadmin declare queue queue_type=quorum"
- "cmd:rabbitmq-diagnostics check_if_cluster_has_classic_queue_mirroring_policy"
concepts: [quorum-queues, shovel]
assumes: [What's different in 4.x]
workspace:
  type: vhost
  setup:
    exchanges:
    - {name: orders, type: direct}
    queues:
    - {name: orders}
    bindings:
    - {source: orders, destination: orders, routing_key: order}
    policies:
    - {name: orders-ha, pattern: "^orders$", definition: {ha-mode: exactly, ha-params: 2, ha-sync-mode: automatic}, apply_to: queues}
    publish:
    - {routing_key: orders, count: 3000, body: "order-{n}"}
console:
  nodes: [rmq1, rmq2, rmq3]
  examples:
  - rabbitmqadmin -V $VHOST declare queue name=orders.q queue_type=quorum durable=true
  - rabbitmqadmin -V $VHOST declare binding source=orders destination=orders.q routing_key=order
  - rabbitmqadmin -V $VHOST delete binding source=orders destination_type=queue destination=orders properties_key=order
  - "rabbitmqctl set_parameter -p $VHOST shovel drain-orders '{\"src-uri\":\"amqp:///$VHOST\",\"src-queue\":\"orders\",\"dest-uri\":\"amqp:///$VHOST\",\"dest-queue\":\"orders.q\",\"src-delete-after\":\"queue-length\"}'"
  - rabbitmqctl list_queues -p $VHOST name type messages
  - rabbitmqctl shovel_status
checks:
- id: bind-first
  type: console
  title: New messages could reach `orders.q` before `orders` stopped getting them
  regex: "declare binding .*orders\\.q"
  before: "delete binding"
  hint: >-
    Bind the new queue first, then unbind the old one. The other way round,
    anything published in between matches no binding and is dropped.
- id: new-queue
  type: queue
  title: "`orders.q` is a quorum queue holding all 3000 messages, exactly once"
  where: {name: orders.q, type: quorum, messages: 3000}
  hint: >-
    `orders.q` should end with exactly the 3000 messages `orders` had. More
    means something copied twice; fewer means something was lost or is
    still in `orders`.
- id: new-binding
  type: binding
  title: "The `orders` exchange routes `order` to `orders.q`"
  where: {source: orders, destination: orders.q, routing_key: order}
- id: old-unbound
  type: binding
  title: "The `orders` exchange no longer routes to the old queue"
  where: {source: orders, destination: orders}
  count: {max: 0}
  hint: "`rabbitmqadmin -V $VHOST delete binding source=orders destination_type=queue destination=orders properties_key=order`."
- id: old-empty
  type: queue
  title: The old `orders` queue is empty
  where: {name: orders, messages: 0}
  hint: >-
    A dynamic shovel moves the backlog: `rabbitmqctl set_parameter -p $VHOST
    shovel drain-orders '{...}'` with `src-queue` `orders`, `dest-queue`
    `orders.q` and `src-delete-after` `queue-length`, so it stops (and
    removes itself) once it has moved what was there.
hints:
- "Quorum queues are declared, not converted: `rabbitmqadmin -V $VHOST declare queue name=orders.q queue_type=quorum durable=true`. A queue's type can't change, and a policy can't make a classic queue a quorum queue."
- "Switch the routing: bind `orders.q` to the `orders` exchange with key `order`, then delete the old binding. New messages now go to `orders.q` only."
- "Move the backlog with a shovel (the example line in the console). `rabbitmqctl list_queues -p $VHOST name type messages` until `orders` is 0, and `orders.q` is 3000."
---

Before upgrading a 3.13 cluster to 4.x, every classic mirrored queue must
be replaced by a **quorum queue**. Because a queue's type (`x-queue-type`)
is immutable once declared — and no policy can convert a classic queue in
place — you migrate by creating a new quorum queue alongside the old one
and moving traffic and backlog across safely.

```text
  1. Declare     [orders (classic)]   [orders.q (quorum)]
                        ▲
  2. Bind new    [exchange: orders] ──────────► [orders.q]
     BEFORE             │ (then unbind old)
     unbinding old      X
                                  dynamic shovel
  3. Drain       [orders (3000)] ══════════════► [orders.q]
                 (on-confirm ack, delete-after: queue-length)
```

### The four-step migration sequence

1. **Declare the quorum queue** alongside the classic one (`orders.q`, or
   the same name inside a new vhost if consumers cannot change queue names).
2. **Switch routing: bind new *before* unbinding old.** With exchange-based
   publishing, this is a zero-code broker change. Binding `orders.q` first
   and deleting the `orders` binding second guarantees there is never a
   window where published messages match no binding and get silently
   dropped. (Publishers that bypass exchanges and publish directly to the
   default exchange with the queue name require a config update instead.)
3. **Move the backlog with a dynamic Shovel** (or let existing consumers
   drain the old queue naturally before re-pointing them). A dynamic shovel
   is a runtime parameter inside the broker: it consumes from `src-queue`,
   republishes to `dest-queue`, and only acknowledges each source message
   **after** the destination confirms it (`ack-mode: on-confirm` by
   default), preventing message loss. Setting
   `"src-delete-after": "queue-length"` tells the shovel to snapshot the
   current backlog, move exactly those messages, and automatically remove
   itself when done.
4. **Move consumers** to `orders.q`, then delete the empty classic queue
   and its `ha-*` policy. Once every mirroring policy is gone,
   `rabbitmq-diagnostics check_if_cluster_has_classic_queue_mirroring_policy`
   passes and the cluster is ready for 4.x.

> [!IMPORTANT]
> **Test consumers before migrating.** Quorum queues are always durable,
> keep message bodies on disk, enforce a default `delivery-limit` of 20 in
> 4.x, and do not support `exclusive`, lazy mode, or global QoS (`global=true`).
> Message priorities also differ (unsupported in 3.13; two levels in 4.x).

## Try it

In `$VHOST`, `orders` is a classic mirrored queue holding **3000 messages**,
bound to the `orders` direct exchange with routing key `order`. Migrate it
to a quorum queue named **`orders.q`** with zero lost or duplicated
messages:

1. Declare `orders.q` as a durable quorum queue
   (`queue_type=quorum durable=true`).
2. Bind `orders.q` to the `orders` exchange with routing key `order`,
   **then** delete the old binding to `orders`.
3. Create a dynamic shovel `drain-orders` with
   `"src-delete-after": "queue-length"` to move all 3000 messages from
   `orders` into `orders.q`.
4. Watch `rabbitmqctl list_queues -p $VHOST name type messages` (and
   `rabbitmqctl shovel_status`) until `orders` is `0` and `orders.q` holds
   all `3000`.

