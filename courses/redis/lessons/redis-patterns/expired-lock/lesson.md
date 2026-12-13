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

A lock with a TTL frees a seat when a buyer walks away—but Redis cannot tell the difference between a process that crashed and a process that is simply slow. A sluggish payment gateway, a garbage-collection pause, a VM live migration, or a network hiccup can stall Buyer A past the lock's 500 ms TTL. Redis expires the lock, Buyer B acquires it, and both buyers end up believing they own seat `A3`:

```text
t=0.0 s   0.5 s        0.8 s     0.9 s         1.5 s
A: hold ── payment stalls ...................  book (paid)
          hold expires!
B:                     hold ───▶ book (paid)
                                               double-booked!
```

Even if Buyer A checked `GET hold:gig-7:A3` right before calling `book()`, a pause can happen *between* that check and the write. No client-side check and no lock TTL—no matter how long—can stop a stalled holder from waking up and writing stale state. The only component that can guarantee mutual exclusion is **the storage layer itself refusing the stale write**.

### Fencing tokens

The fix is to attach a monotonically increasing **fencing token** to every lock grant. In `main.py`, `acquire()` already does this: right after `SET hold:<seat> ... NX PX 500`, it calls `INCR fence:<seat>`, giving Buyer A token `1` and Buyer B token `2`.

Every write to the booking store (`seat:<seat>`) carries its holder's fencing token. The store records the highest `fence` it has accepted and atomically rejects any write with a strictly lower token:

```text
A: book(A3, pending, fence=1) -> accepted (highest: 1)
B: book(A3, pending, fence=2) -> accepted (highest: 2)
B: book(A3, paid,    fence=2) -> accepted (2 >= 2)
A: book(A3, paid,    fence=1) -> refused  (1 < 2)
```

Notice that an *equal* token is allowed—the same holder writes `pending` before payment and `paid` after payment using the same fence. Only a *lower* token proves a newer holder has already taken over.

Because reading the stored `fence` and updating the hash must be indivisible, put both steps in a short Lua script:

```lua
local seen = tonumber(redis.call('HGET', KEYS[1], 'fence') or '0')
if tonumber(ARGV[3]) < seen then
  return 0
end
redis.call('HSET', KEYS[1], 'buyer', ARGV[1], 'status', ARGV[2], 'fence', ARGV[3])
return 1
```

In `redis-py`, register the script once and return `True` when it returns `1`, `False` when it refuses with `0`:

```python
book_script = r.register_script(LUA_BOOK)
accepted = book_script(keys=[f"seat:{seat}"], args=[buyer, status, fence]) == 1
```

This same design works when your booking store is Postgres or another database (`UPDATE seats SET ... WHERE id = :id AND fence <= :fence`). The Redis lock handles efficiency (preventing two buyers from racing to the payment gateway in the normal case), while the fencing token guarantees correctness when timing goes wrong.

> [!NOTE]
> **Why Redlock does not solve this.** Redlock acquires a lock across a majority of independent Redis primaries so the lock survives a node failure. It does *not* protect against a client pausing past the TTL: a paused holder loses a Redlock the same way it loses a single-node lock. If you need true correctness against double-writes, you need fencing tokens at the storage layer regardless of whether the lock lives on one Redis node or five. (`redis-py`'s `Lock.extend()` only helps if the paused process actually gets CPU time to call it before expiry.)

## Common traps

- **Raising `LOCK_TTL_MS` instead of fencing.** Turning a 500 ms TTL into 5,000 ms only delays the bug; payment gateways, GC pauses, and network stalls have no hard upper bound.
- **Checking `hold:<seat>` in Python before calling `HSET`.** A pause can still land between the check and the write. The fence check must run atomically with the write on the store.
- **Rejecting equal fencing tokens (`<=` instead of `<`).** Buyer B writes `pending` with `fence=2` and then `paid` with `fence=2`; rejecting equal tokens blocks the legitimate holder from completing checkout.

## Try it

In `main.py`, `acquire()` and `release()` already implement a 500 ms lock and return `(token, fence)`. For each of five seats (`gig-7:A1` through `gig-7:A5`), Buyer A acquires the seat at `t=0`, writes `pending`, and stalls at the payment provider for 1.5 s. Buyer B arrives at `t=0.8 s`, acquires the expired seat, and completes payment in 0.1 s. Right now, `book()` blindly runs `r.hset(...)` and returns `True`, so both buyers append an order to the `orders` stream and Buyer A's late write overwrites Buyer B's record.

Run the starter first to see all five seats double-booked. Then update `book(seat, buyer, status, fence)` (leaving `acquire`, `LOCK_TTL_MS = 500`, and the traffic harness untouched) so that:

1. `seat:<seat>` atomically compares the incoming `fence` against the stored `fence` field (defaulting to `0` if absent).
2. Writes with `fence < seen` are rejected and `book()` returns `False`.
3. Writes with `fence >= seen` update `buyer`, `status`, and `fence` on `seat:<seat>` and return `True`.

### What to look for

In the Commands tab, `INCR fence:gig-7:A3` returns `1` for Buyer A and `2` for Buyer B. With fencing in place, Buyer A's delayed `paid` write returns `0` from your Lua script, `orders` contains exactly 5 entries (one per seat, all for `buyer-b`), `stale_refused` is `5`, and each `seat:*` hash in the Keys tab shows `buyer=buyer-b`, `status=paid`, and `fence=2`.
