---
title: Entries nobody finishes
summary: A worker died holding 20 orders, and one order fails every time. Claim idle entries with XAUTOCLAIM and set poison entries aside after a few deliveries.
kind: code
minutes: 9
stage: failure
concepts: [consumer-groups]
assumes: [Consumer groups and acknowledgements]
sources:
- "target/redis/src/t_stream.c#xautoclaimCommand"
- "target/redis/src/t_stream.c#xpendingCommand"
- "docs/evidence/streams_pubsub.py"
runtime: {timeout: 30}
redis:
  topology: standalone
  seed:
  # 50 orders; worker-1 read the first 20 and died before acknowledging any of them.
  - {gen: stream, key: orders, count: 50, fields: {order_id: "order-{i}", amount: "35"}, group: mailer, read: 20, consumer: worker-1}
checks:
- id: pending
  type: stream
  title: "Group `mailer` has nothing pending at the end"
  key: orders
  group: mailer
  pending: 0
  hint: "`>` only ever returns entries never delivered to anyone. Who will deliver worker-1's again?"
- id: claimed
  type: commands
  title: The worker claimed idle entries
  cmd: [XAUTOCLAIM, XCLAIM]
  args: [orders, mailer]
  err: none
  count: {min: 1}
- id: sent
  type: value
  title: All 49 deliverable orders got their email, once each
  key: "mailer:sends"
  equals: 49
- id: dead
  type: stream
  title: "The order that always fails was moved to `orders:dead`"
  key: "orders:dead"
  length: 1
  hint: An entry that fails on every attempt would otherwise be claimed and retried for ever.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Run the starter and read its last line: how many entries are still pending, and which consumer holds them (XPENDING in the stream check)?"
- "`r.xautoclaim(stream, group, me, min_idle_time=ms, start_id='0-0', count=50)` returns a next cursor, the claimed entries and deleted ids; loop until the cursor is `0-0`."
- "Each delivery, claims included, adds one to an entry's delivery count; `r.xpending_range(stream, group, '-', '+', n, consumername=me)` shows it as `times_delivered`."
---

The mailer worker `worker-1` read a batch of 20 orders and was killed before sending any
of them. A new worker starts, reads with `>`, and sends everything that arrives from then
on. The 20 orders stay pending, owned by a consumer that will never come back, and those
customers never get their confirmation. The evidence run shows it: after `worker-1` died
holding 5 entries, `worker-2` reading `>` got only the never-delivered ones.

A second problem hides in the same place: an order whose email address is invalid fails
on every attempt. Retried for ever, it stays pending for ever.

### Claiming idle entries

Each pending entry has an owner, an **idle time** (since it was last delivered) and a
**delivery count**. An entry idle much longer than processing normally takes belongs to a
consumer that is dead or stuck. **XAUTOCLAIM** transfers such entries to you:

```text
XAUTOCLAIM orders mailer worker-2 500 0-0 COUNT 50
-> next cursor, [entries now owned by worker-2], [ids deleted meanwhile]
```

It scans the pending list from the cursor, takes up to 50 entries idle at least 500 ms,
makes `worker-2` their owner, resets their idle time and adds one to their delivery
count. Loop until the cursor comes back as `0-0`. `XCLAIM` does the same for ids you name
(found with XPENDING).

Pick the idle threshold well above your slowest normal processing time: too low, and two
live workers steal each other's entries and process them twice.

### Poison entries

The delivery count is how you notice an entry that never succeeds. After N deliveries
(3 here), stop retrying: copy it to a **dead-letter** stream for a person or a separate
job to look at, then XACK it so it leaves the pending list.

```text
XPENDING orders mailer - + 10 worker-2
1) 1765500000123-33  worker-2  idle 512  delivered 3
```

## Common traps

- **Reading only `>`.** Entries delivered to a dead consumer are never delivered again.
- **Claiming with a min idle time of 0.** Entries a live worker is still processing get
  processed twice.
- **Retrying poison for ever.** It is claimed, fails, and is claimed again, every round.

## Try it

Before the run, `orders` holds 50 orders and group `mailer` has 20 of them pending at
`worker-1`, which is gone. One order can never be sent (`mailer.send` raises
`BadAddress`). Change `main.py`, which runs as `worker-2`, so that it:

- claims entries pending longer than `CLAIM_IDLE_MS` and processes them,
- moves an entry that has been delivered `MAX_DELIVERIES` times to the stream
  `orders:dead` and acknowledges it,
- keeps going until nothing is pending.

### What to look for

The starter sends 29 emails and leaves 21 entries pending. Yours sends 49, moves one
order to `orders:dead`, and the Commands tab shows XAUTOCLAIM taking `worker-1`'s entries.
