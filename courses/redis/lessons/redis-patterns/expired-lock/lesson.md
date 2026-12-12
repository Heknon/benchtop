---
title: When the lock expires mid-work
summary: A buyer's payment stalls past the hold's TTL, a second buyer takes the seat, and both are sold it. Fence the writes so the booking store refuses the stale holder.
kind: code
minutes: 10
stage: failure
concepts: [distributed-locks, fencing-tokens, redlock]
assumes: [Holding a seat with a lock]
sources:
- "target/redis-py/redis/lock.py#Lock"
- "docs/evidence/atomicity.py"
- "target/redis/src/t_string.c#incrbyCommand"
runtime: {timeout: 30, env: {MALLOC_ARENA_MAX: "2"}}  # threads within the memory limit
redis:
  topology: standalone
checks:
- id: orders
  type: stream
  title: "Five seats, five orders in `orders`"
  key: orders
  length: 5
  fail: "`orders` doesn't hold exactly one order per seat."
  hint: "Read the Commands tab for one seat: A's hold expires 0.5 s in, B holds and pays at 0.9 s, A wakes up at 1.5 s and books too. Nothing told A that its hold was gone."
- id: owner
  type: value
  title: "Seat A3 belongs to buyer B, the buyer who held it last"
  key: "seat:gig-7:A3"
  field: buyer
  equals: buyer-b
  hint: "The record ends up with whoever wrote last. A wrote last, with the oldest fencing token."
- id: paid
  type: value
  title: "Seat A3's record says `paid`"
  key: "seat:gig-7:A3"
  field: status
  equals: paid
- id: report
  type: report
  title: "The store refused A's five stale writes; no seat was sold twice"
  json: {double_booked: 0, stale_refused: 5}
- id: ttl
  type: commands
  title: "The holds kept their 500 ms TTL"
  cmd: SET
  args: ["~^hold:", null, "~(?i)^px$", "500"]
  count: {min: 10}
  hint: "A longer TTL moves the problem, it doesn't remove it: payments can always take longer than the TTL. Leave `LOCK_TTL_MS` at 500 and make the store safe instead."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Every `acquire` returns a fencing token from `INCR fence:<seat>`: A gets 1, B gets 2. When A's late write arrives, the store has already seen 2."
- "Keep the highest fence the store has accepted in the seat's record, and refuse any write whose fence is lower. Equal is fine: it is the same holder writing again."
- "The comparison and the HSET must happen together on the server: a short Lua script over `seat:<seat>` that returns 0 when the fence is too old."
---

The seat hold from the previous lesson expires after its TTL, which is what frees the seat
when a buyer walks away. The holder can't tell the difference between walking away and
being slow. A payment that takes 6 s, a garbage-collection pause, a VM migration or a
network stall all look the same to Redis: the TTL runs out and the next buyer gets the
hold.

```text
       0 s        0.5 s        0.8 s     0.9 s       1.5 s
A:  hold A3 ─── payment stalls .......................  book A3 (paid)
                  hold expires
B:                             hold A3 ── book A3 (paid)
                                                      → seat sold twice
```

A doesn't know it lost the hold. It checked before paying, and it would check again after,
but a pause can happen between any check and the write that follows it. No lock with a
TTL, in Redis or anywhere else, can stop the old holder from acting on old beliefs. What
can stop it is **the resource refusing the write**.

### Fencing tokens

Each time a hold is granted, the holder also gets a number that only grows: a **fencing
token**. Here it comes from `INCR fence:<seat>` (1 for A, 2 for B). Every write to the
booking store carries it, and the store remembers the highest token it has accepted. A
write with a lower token comes from a holder that has since been replaced, and is refused:

```text
A: book(A3, pending, fence=1)   accepted   (highest: 1)
B: book(A3, pending, fence=2)   accepted   (highest: 2)
B: book(A3, paid,    fence=2)   accepted
A: book(A3, paid,    fence=1)   refused: 1 < 2
```

This works whatever the timing, and it works when the store is not Redis at all: a
database can check `WHERE fence <= :fence` in its UPDATE. The lock is still useful (it keeps
two buyers from paying for the same seat most of the time); the fence makes the rare
overlap harmless.

### Redlock doesn't change this

**Redlock** takes a lock on a majority of several independent Redis primaries, so the lock
survives one of them failing. It protects against losing a Redis node, not against a slow
holder: a holder paused past the TTL loses a Redlock exactly as it loses a single-node
lock, and nothing tells it. This is the core of the long-running debate about Redlock: for
correctness, you need fencing anyway, and then a single Redis is usually enough. redis-py's
`Lock` is a single-instance lock; its `extend()` and `reacquire()` push the TTL out while
you work, which helps only if the code gets to run them before the TTL ends.

### The task

`main.py` runs two buyers for each of five seats. A holds the seat (500 ms TTL), records a
`pending` booking, then its payment stalls for 1.5 s. B arrives 0.8 s in, finds the seat
free, holds it, and books and pays quickly. Then A finishes. Each successful `paid` booking
adds an order to `orders`.

`acquire` and the 500 ms TTL stay as they are. Change `book` so that the store
(`seat:<seat>`, a hash with `buyer`, `status`, `fence`) refuses a write with an older fence
than the highest it has accepted, and returns False when it does. Then each seat is sold
once, to B.

## Common traps

- **A longer TTL.** It turns "A pauses 1.5 s" into "A pauses 15 s". Payments, GC and
  networks have no upper bound.
- **Checking the hold before writing.** A can pause between the check and the write. The
  check has to be made by whatever applies the write, in the same step.
- **Refusing equal tokens.** A holder writes more than once (pending, then paid) with the
  same token; only lower tokens are stale.

## Try it

Run the starter: each seat gets two orders. Then add the fence check in `book`.

### What to look for

In the Commands tab, each seat's `INCR fence:<seat>` returns 1 for A and 2 for B. With
fencing, A's final write is refused (the script returns 0) and the Keys tab shows each
`seat:*` record with `buyer-b`, `paid` and fence 2.
