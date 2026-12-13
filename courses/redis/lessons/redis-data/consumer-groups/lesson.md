---
title: Consumer groups and acknowledgements
summary: Share a stream's entries between two workers with a consumer group, so each order is processed once, and acknowledge each one when it is done.
kind: code
minutes: 10
stage: options
concepts: [consumer-groups]
assumes: [Orders as a stream]
sources:
- "target/redis/src/t_stream.c#xreadCommand"
- "target/redis/src/t_stream.c#xackCommand"
- "target/redis/src/t_stream.c#xgroupCommand"
- "docs/evidence/streams_pubsub.py"
runtime: {timeout: 30}
redis:
  topology: standalone
  seed:
  - {gen: stream, key: orders, count: 200, fields: {order_id: "order-{i}", amount: "35"}}
checks:
- id: once
  type: value
  title: "200 orders, 200 emails: each was sent once"
  key: "mailer:sends"
  equals: 200
  hint: "Two readers of a stream each see every entry. What makes the second worker skip what the first one took?"
- id: all
  type: value
  title: Every order got its email
  key: "mailer:orders"
  length: 200
- id: pending
  type: stream
  title: "Group `mailer` has nothing pending: every entry was acknowledged"
  key: orders
  group: mailer
  pending: 0
  hint: "An entry delivered to a consumer stays in the group's pending list until it is acknowledged."
- id: worker-1
  type: commands
  title: worker-1 read as a consumer of the group
  cmd: XREADGROUP
  args: [GROUP, mailer, worker-1]
  err: none
  count: {min: 1}
- id: worker-2
  type: commands
  title: worker-2 read as a consumer of the group
  cmd: XREADGROUP
  args: [GROUP, mailer, worker-2]
  err: none
  count: {min: 1}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`r.xgroup_create('orders', 'mailer', id='0')` creates the group; it fails with BUSYGROUP if it exists."
- "`r.xreadgroup('mailer', name, {'orders': '>'}, count=10, block=500)` returns entries no consumer in the group has been given yet."
- "`r.xack('orders', 'mailer', entry_id)` after the email is sent; XPENDING shows what is still unacknowledged."
---

Your mailer reads the `orders` stream with `XREAD`. Traffic doubles, so you spin up a second copy of the mailer to send confirmation emails twice as fast. Immediately, every customer receives two identical emails.

That happens because `XREAD` is a broadcast cursor: every independent reader tracks its own position and receives *every* entry in the stream. That is exactly what you want between two different services (analytics and the mailer should both see every order), and the opposite of what you want when two instances of the *same* service are trying to split the workload.

### How consumer groups work under the hood

A **consumer group** is a server-side cursor on a stream that coordinates a pool of named **consumers** (`worker-1`, `worker-2`, ...). Redis tracks two pieces of state for every group:

1. **`last-delivered-id`:** the highest entry ID handed out to *anyone* in the group. When a consumer asks for `>`, Redis hands it the next never-delivered entries and advances `last-delivered-id`, so no other consumer in the group receives those same entries.
2. **Pending Entries List (PEL):** every entry delivered to a consumer stays in the group's PEL—tagged with its owning consumer, how long it has been idle, and how many times it was delivered—until that consumer explicitly calls `XACK`.

```text
orders: [1] [2] [3] [4] [5] [6] [7] [8] ...
                                 ^ last-delivered-id = 6
group: mailer
  PEL:  5 -> worker-1 (in flight, waiting for XACK)
        6 -> worker-2 (in flight, waiting for XACK)
```

| Command | redis-py | What it does |
|---|---|---|
| `XGROUP CREATE orders mailer 0 MKSTREAM` | `r.xgroup_create("orders", "mailer", id="0", mkstream=True)` | Create a group starting from the first entry (`"$"` skips existing entries) |
| `XREADGROUP GROUP mailer w1 COUNT 10 BLOCK 500 STREAMS orders >` | `r.xreadgroup("mailer", "w1", {"orders": ">"}, count=10, block=500)` | Claim up to 10 never-delivered entries for `w1` |
| `XACK orders mailer <id>` | `r.xack("orders", "mailer", entry_id)` | Mark `<id>` done and remove it from the PEL |
| `XPENDING orders mailer` | `r.xpending("orders", "mailer")` | Summary of unacknowledged entries in the group |

Consumers are created automatically on their first `XREADGROUP` call—just give each worker a stable name (such as a pod or hostname). Creating a group that already exists raises a `ResponseError` containing `BUSYGROUP`, so wrap `xgroup_create` in a `try/except`:

```python
try:
    r.xgroup_create("orders", "mailer", id="0", mkstream=True)
except redis.ResponseError as e:
    if "BUSYGROUP" not in str(e):
        raise
```

### The pending entries list and `>` vs `0`

The PEL is what turns a stream into a reliable work queue:

- Passing `">"` to `xreadgroup` asks for **new entries never delivered to any consumer in this group**.
- Passing `"0"` (or another concrete ID) asks for **this consumer's own pending entries**—the entries it previously received but never acknowledged. When a crashed worker restarts with the same consumer name, reading `"0"` first lets it finish what it was doing before asking for `">"`. (Handling entries left behind by a consumer that never comes back is covered in the next lesson.)

Always call `XACK` **after** the side effect succeeds, never before. If you acknowledge before sending the email and the worker crashes in between, the order is gone from the PEL and lost forever. Acknowledging after gives at-least-once delivery: a crash before `XACK` means the entry stays pending and can be retried.

## Common traps

- **Skipping `XACK`.** Delivery appears to work normally, but the PEL grows without bound for every entry ever processed, leaking memory and making recovery impossible.
- **Creating the group with `id="$"` when backlog already exists.** `"$"` tells Redis to start *after* the current end of the stream, so any entries already waiting in `orders` are silently skipped by the group.
- **Using `XREAD` instead of `XREADGROUP` across worker replicas.** Every replica receives every entry, duplicating all work.

## Try it

Before your code runs, `orders` is seeded with 200 orders. Right now, `main.py` starts two threads (`worker-1` and `worker-2`) that both call `r.xread`, causing 400 emails to be sent for 200 orders.

Update `main.py` so that:

1. It creates the `mailer` consumer group on `orders` starting at `"0"` (handling `BUSYGROUP` if the group already exists).
2. Each `worker(name)` reads batches with `r.xreadgroup(GROUP, name, {STREAM: ">"}, count=10, block=500)`.
3. After `send(r, fields["order_id"])` completes for each entry, the worker acknowledges it with `r.xack(STREAM, GROUP, entry_id)`.

### What to look for

Run the starter first to see `sent 400 emails for 200 orders`. After your fix, the output reports `sent 200 emails for 200 orders`, the Commands tab shows both `worker-1` and `worker-2` calling `XREADGROUP` and `XACK`, and the `mailer` group ends with 0 pending entries.

