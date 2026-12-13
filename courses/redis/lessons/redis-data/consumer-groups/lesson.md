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

Two copies of the mailer read the `orders` stream with XREAD, to send confirmations
twice as fast. Each customer gets two emails: XREAD gives every reader every entry. That
is right for independent consumers (analytics and the mailer each want everything) and
wrong for copies of one service sharing the work.

### Consumer groups

A **consumer group** is a named cursor on a stream, shared by its **consumers**. Each
entry is delivered to one consumer of the group, and the group remembers which entry went
to whom until that consumer **acknowledges** it.

```text
orders:  1 2 3 4 5 6 7 8 ...
group mailer   last delivered: 6
  worker-1     pending: 5        (delivered, not acknowledged yet)
  worker-2     pending: 6
```

| Command | redis-py | What it does |
|---|---|---|
| `XGROUP CREATE orders mailer 0 MKSTREAM` | `r.xgroup_create("orders", "mailer", id="0", mkstream=True)` | a group starting at the beginning (`$`: only new entries) |
| `XREADGROUP GROUP mailer worker-1 COUNT 10 BLOCK 500 STREAMS orders >` | `r.xreadgroup("mailer", "worker-1", {"orders": ">"}, count=10, block=500)` | up to 10 entries nobody in the group has received |
| `XACK orders mailer <id>` | `r.xack("orders", "mailer", id)` | done: remove from the pending list |
| `XPENDING orders mailer` | `r.xpending("orders", "mailer")` | how many are pending, and per consumer |

Consumers are created on their first XREADGROUP; the name is yours to choose, and should
be stable for a process (its host name, a pod name).

### The pending entries list

Between delivery and XACK an entry sits in the group's **pending entries list** (PEL),
with its consumer, the time since delivery and a delivery count. That is what makes a
group reliable: if a worker dies holding entries, they are still there, attributed to it.
The id `>` asks only for never-delivered entries; giving an explicit id such as `0`
instead re-reads *this consumer's own* pending entries, which is how a restarted worker
picks up where it left off. Recovering entries of a consumer that never comes back is the
next lesson.

Acknowledge after the work, not before: XACK first and a crash in between loses the
entry; XACK after and a crash in between delivers it again (at least once).

## Common traps

- **Never acknowledging.** Everything works, and the PEL grows by every entry ever
  processed.
- **XREAD in each worker.** Each worker sees all entries; the work is done twice.
- **Creating the group at `$`** when entries are already waiting: they are never
  delivered.

## Try it

Before the run, `orders` holds 200 orders. Change `main.py` so the two workers,
`worker-1` and `worker-2`, share them through a group named `mailer`: each order's email
sent once, every entry acknowledged.

### What to look for

The starter sends 400 emails for 200 orders. Yours sends 200, the Commands tab shows both
consumers reading batches, and XPENDING for `mailer` is empty.
