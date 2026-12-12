---
title: Finding things with the CLI
summary: Use rabbitmqctl to find the queue nobody reads and nothing routes to, and purge it.
kind: task
minutes: 8
sources:
- "target/sbin/rabbitmqctl"
- "cmd:rabbitmqctl list_consumers"
concepts: [cli-inspection]
assumes: [Joining and leaving a cluster]
workspace:
  type: vhost
  setup:
    exchanges:
    - {name: orders, type: topic}
    - {name: orders.retry, type: direct}
    - {name: notifications, type: fanout}
    queues:
    - {name: billing}
    - {name: shipping}
    - {name: email}
    - {name: orders.retry.30s}
    - {name: export.2023}
    bindings:
    - {source: orders, destination: billing, routing_key: "order.#"}
    - {source: orders, destination: shipping, routing_key: "order.#"}
    - {source: notifications, destination: email}
    - {source: orders.retry, destination: orders.retry.30s, routing_key: retry}
    publish:
    - {routing_key: billing, count: 50, body: "order {i}"}
    - {routing_key: orders.retry.30s, count: 300, body: "retry {i}"}
    - {routing_key: export.2023, count: 4000, body: "row {i}"}
console:
  examples:
  - rabbitmqctl list_queues -p $VHOST name messages consumers
  - rabbitmqctl list_bindings -p $VHOST source_name destination_name routing_key
  - rabbitmqctl list_consumers -p $VHOST
checks:
- id: listed
  type: console
  title: You listed queues with their message and consumer counts
  regex: "list_queues.*messages.*consumers|list_queues.*consumers.*messages"
  before: purge_queue
  hint: "`rabbitmqctl list_queues -p $VHOST name messages consumers` shows both columns. Look before you purge."
- id: bindings
  type: console
  title: You checked the bindings before purging
  regex: "list_bindings"
  before: purge_queue
  hint: A queue with messages and no consumers might still be fed by an exchange. `rabbitmqctl list_bindings -p $VHOST` tells you.
- id: purged
  type: queue
  title: "The forgotten queue `export.2023` is empty, and still exists"
  where: {name: export.2023, messages: 0}
  hint: "`rabbitmqctl purge_queue -p $VHOST <queue>` removes its messages and keeps the queue. `delete_queue` would remove the queue too."
- id: retry-kept
  type: queue
  title: "`orders.retry.30s` still holds its 300 messages"
  where: {name: orders.retry.30s, messages: 300}
  hint: That queue has no consumers either, but an exchange routes to it. It's a delay queue, part of the retry path; its messages are waiting on purpose.
- id: billing-kept
  type: queue
  title: "`billing` still holds its 50 messages"
  where: {name: billing, messages: 50}
hints:
- "`list_queues` takes column names: `name messages consumers` is the classic first look."
- "Every queue has a binding from the default exchange (`source_name` empty). Ignore that one: it's the queue's name as a routing key."
- "The queue with thousands of messages, no consumers and only the default binding is `export.2023`: `rabbitmqctl purge_queue -p $VHOST export.2023`."
---

The management UI is handy for eyeballing one queue on a quiet afternoon. On
call at 3 a.m., across dozens of queues and multiple vhosts — or when the
management plugin itself is sluggish under heavy load — `rabbitmqctl` is your
most reliable instrument. It talks directly to the Erlang VM, can be piped
and scripted (`--formatter json` or `--formatter table`), and queries live
state.

Unlike the management UI, which displays statistics sampled every few
seconds, `rabbitmqctl list_queues` asks each queue process directly for its
current counters. Every `list_*` command accepts the exact columns you want
(run `rabbitmqctl list_queues --help` to see all available columns):

```sh
# Queue depth, unacked work, and active consumer count
rabbitmqctl list_queues -p <vhost> name messages messages_unacknowledged consumers

# Which exchanges route to which queues (and with what routing key)
rabbitmqctl list_bindings -p <vhost> source_name destination_name routing_key

# Active consumers: queue, channel pid, prefetch limit, and ack mode
rabbitmqctl list_consumers -p <vhost>

# Client connections: user, peer IP, open channels, and flow/blocking state
rabbitmqctl list_connections name user peer_host channels state
```

### Telling an abandoned queue from a healthy idle queue

When disk usage creeps up, one common culprit is an **orphaned queue** left
behind by a retired service or a renamed consumer. Messages pile up, nothing
reads them, and every node restart takes longer because RabbitMQ has to
recover that index from disk.

Do not purge a queue just because `consumers` is `0`, though. Two very
legitimate patterns also have zero consumers:

- **Delay (TTL) queues**, where an exchange routes messages in to wait for a
  per-message or per-queue TTL before dead-lettering them back to a work
  queue.
- **Batch-job queues** that fill up during the day and are drained by a
  scheduled worker.

Checking `list_bindings` tells the difference. Every queue automatically has
one implicit binding from the **default exchange** (shown with an empty
`source_name` and the queue's own name as `routing_key`). If a queue has
messages, zero consumers, and **no binding other than that default one**,
nothing in your routing topology is feeding it anymore.

When you clean up an abandoned queue, know the difference between two
destructive commands:

- `rabbitmqctl purge_queue -p <vhost> <queue>` drops all *ready* messages
  from the queue while keeping the queue definition and bindings intact.
- `rabbitmqctl delete_queue -p <vhost> <queue>` removes the queue itself
  (along with its messages and bindings).

## Try it

Disk usage on the node hosting your vhost `$VHOST` is climbing. Using only
the console:

1. Run `rabbitmqctl list_queues -p $VHOST name messages consumers` to find
   which queues hold messages and have no consumers.
2. Run `rabbitmqctl list_bindings -p $VHOST source_name destination_name routing_key`
   *before* touching any queue, to distinguish delay queues from truly
   unrouted queues.
3. **Purge** the forgotten queue so its message count drops to `0` while the
   queue itself remains declared (the data team wants to keep it empty).

Leave every other queue's messages untouched.

> [!NOTE]
> Always inspect bindings before purging. Purging a retry or delay queue
> silently drops in-flight work that was supposed to be redelivered later.

