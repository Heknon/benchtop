---
title: Unsynchronised mirrors
summary: Find the queues whose mirrors are missing messages, and synchronise them.
kind: task
minutes: 8
concepts: [mirror-sync]
assumes: [Mirroring with a policy]
workspace:
  type: vhost
  setup:
    queues:
    - {name: payments}
    - {name: refunds}
    - {name: ledger}
    - {name: scratch}
    publish:
    - {routing_key: payments, count: 2000, body: "payment {i}"}
    - {routing_key: refunds, count: 500, body: "refund {i}"}
    - {routing_key: ledger, count: 1500, body: "entry {i}"}
    after_publish:
      policies:
      - {name: ha-money, pattern: "^(payments|refunds|ledger)$", definition: {ha-mode: exactly, ha-params: 2, ha-sync-mode: manual}}
console:
  examples:
  - rabbitmqctl list_queues -p $VHOST name messages slave_pids synchronised_slave_pids
checks:
- id: looked
  type: console
  title: You listed which mirrors were synchronised before changing anything
  regex: "list_queues.*synchronised_slave_pids"
  before: sync_queue|set_policy
  hint: Start with `rabbitmqctl list_queues -p $VHOST name messages slave_pids synchronised_slave_pids`.
- id: synced
  type: queue
  title: Every mirrored queue's mirror is synchronised
  where: {name: "~^(payments|refunds|ledger)$", mirror_count: 1, unsynced_mirror_count: 0}
  count: {min: 3, max: 3}
  hint: "`rabbitmqctl sync_queue -p $VHOST <queue>` copies the messages to the mirror. While it runs, the queue is blocked."
- id: kept
  type: queue
  title: "No messages were lost: `payments` still holds 2000"
  where: {name: payments, messages: 2000}
  hint: Synchronising never removes messages. Purging would, and so would deleting the queue.
hints:
- "A mirror added to a queue that already has messages starts empty. With `ha-sync-mode: manual` it stays unsynchronised until those old messages are consumed, or until you sync it."
- "`rabbitmqctl sync_queue -p $VHOST payments`, and the same for the others."
- "Or switch the policy to `ha-sync-mode: automatic`, which syncs existing unsynchronised mirrors too. Know what that costs on a 10-million-message queue first."
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_mirror_queue_sync.beam"
- "cmd:rabbitmqctl sync_queue"
---

When a new mirror joins a classic queue that already holds messages—either
because you just applied a mirroring policy or because a node restarted after
maintenance or a crash—that mirror starts **completely empty**.

From the moment it joins, the leader replicates every **new** message (and
every ack) to the mirror, so the mirror stays current on new traffic. However,
it is missing every message that was already in the queue before it joined:

```text
  Leader: [ old_1..old_N, new_1, new_2 ]
  Mirror: [               new_1, new_2 ]  <- UNSYNCED
            <-- missing -->
```

Because of that gap, the mirror is **unsynchronised**. Until it catches up,
promoting it on failover would permanently lose `old_1..old_N`—which is why
RabbitMQ refuses to promote an unsynchronised mirror on a clean shutdown
(covered in the next lesson).

### Two ways an unsynchronised mirror catches up

1. **Natural drain:** consumers work through `old_1..old_N`. The instant the
   last pre-existing message is acknowledged, the leader and mirror hold the
   exact same set of messages and the mirror becomes synchronised automatically
   with **zero blocking**.
2. **Explicit synchronisation:** the leader copies its existing backlog to the
   mirror in batches—either automatically (`ha-sync-mode: automatic`) or on
   demand (`rabbitmqctl sync_queue -p <vhost> <queue>`).

### The catch: synchronisation blocks the queue

While a classic mirrored queue is synchronising, **the queue is completely
blocked**—no publishes, no deliveries, and no acks are processed until the copy
finishes (or is cancelled with `cancel_sync_queue`). Copying 1,000 small
messages takes a fraction of a second; copying 10 million messages can freeze a
production queue for minutes.

| Behaviour | `ha-sync-mode: automatic` | `ha-sync-mode: manual` (default) |
|---|---|---|
| On mirror join / node restart | Copies backlog immediately; queue blocked during copy | Mirror stays unsynced until old messages drain or you run `sync_queue` |
| Operational risk | Long stalls on deep queues during restarts | Failover may refuse to promote (or lose data) if the leader goes down before drain |

## Try it

Someone applied a mirroring policy with `ha-sync-mode: manual` to three queues
in your vhost (`payments`, `refunds`, `ledger`) that already had messages in
them.

1. **Inspect first** (before changing anything) to see which mirrors are
   behind:
   `rabbitmqctl list_queues -p $VHOST name messages slave_pids synchronised_slave_pids`
2. Synchronise every unsynchronised mirror without losing a message.
3. Re-run `list_queues` to confirm every PID in `slave_pids` now also appears
   in `synchronised_slave_pids` and that all messages are intact.

> [!TIP]
> Reading `slave_pids` next to `synchronised_slave_pids` is your fastest health
> check before any node maintenance: any PID present in the first column but
> missing from the second is a mirror that is behind.
