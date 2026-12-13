---
title: Holding a seat with a lock
summary: Hold a seat with SET NX PX and an owner token, so one buyer gets it, an abandoned hold frees itself, and a release never removes someone else's hold.
kind: code
minutes: 8
stage: happy
concepts: [distributed-locks]
assumes: [Keys that expire]
sources:
- "target/redis-py/redis/lock.py#Lock"
- "target/redis/src/t_string.c#setGenericCommand"
- "docs/evidence/atomicity.py"
runtime: {timeout: 30, env: {MALLOC_ARENA_MAX: "2"}}  # threads within the memory limit
redis:
  topology: standalone
  events:
  # The second command whose first argument is hold:gig-7:B8 (the first is X's SET) runs at
  # once, but its reply reaches the program 800 ms late.
  - {op: hold, node: redis, cmd: "*", key: "hold:gig-7:B8", skip: 1, ms: 800, count: 1, note: "a reply about hold:gig-7:B8 is held for 800 ms"}
checks:
- id: one-buyer
  type: value
  title: "One of the ten buyers booked A12"
  key: "booked:gig-7:A12"
  length: 1
  hint: "Checking that the hold is free and then setting it are two steps; ten buyers can all pass the check. `SET ... NX` does both at once."
- id: expired
  type: value
  title: "B7: X's late release left Y's hold in place"
  key: "hold:gig-7:B7"
  equals: "~^buyer-y-"
  fail: "`hold:gig-7:B7` doesn't belong to Y at the end of the run."
  hint: "When X releases, its 300 ms hold expired long ago and the key holds Y's token. What does your release delete? And could Y take the seat at all, if X's hold never expired?"
- id: stalled
  type: value
  title: "B8: a release whose reply was delayed didn't remove Y's hold"
  key: "hold:gig-7:B8"
  equals: "~^buyer-y-"
  fail: "`hold:gig-7:B8` doesn't belong to Y at the end of the run."
  hint: "Look at the held command in the Commands tab. If your release reads the token, compares it in Python and then deletes, X's hold can expire and Y's appear between the read and the delete."
- id: abandoned
  type: keys
  title: "Every hold expires by itself, including Z's abandoned hold on C3"
  pattern: "hold:*"
  count: {min: 1}
  ttl: {min: 1, max: 60}
- id: lab
  type: commands
  title: The lab delayed one reply about B8
  cmd: "~."
  held: true
  count: {min: 1}
  pass: "The lab held one reply back, as planned."
  fail: "The lab held fewer replies than planned: your program sent fewer commands than the scene needs."
  hint: This check is about the lab, not your program.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`r.set(key, token, nx=True, px=ttl_ms)` takes the hold only if nobody has it, with a TTL, in one command."
- "A release has to compare the stored token with yours and delete only on a match, as one step: a two-line Lua script run with `r.register_script(...)`."
- "redis-py's `r.lock(name, timeout=...)` does the same (`acquire(token=...)`, `release()`); the checks don't mind which you use, as long as the keys are `hold:<seat>`."
---

When concert tickets go on sale, ten buyers click seat `A12` at the same instant. Whoever gets the seat needs a five-minute hold while entering payment details; nobody else may book `A12` during that window. And if that buyer closes their browser tab and walks away, the seat cannot stay locked until the show starts.

A **distributed lock** in Redis solves this by using a key's existence to represent ownership. Every piece of a safe acquisition fits into a single atomic command:

```text
SET hold:gig-7:A12 buyer-3-9f2c NX PX 300000
                   ^ owner token ^  ^ expires in 300 s
                                 only if key does not exist
```

- **`NX` (Not Exists)** makes check-and-acquire one atomic operation. A two-step `GET` then `SET` lets all ten buyers see "free" before any of them writes, causing double-bookings.
- **`PX` (or `EX`)** gives the hold a finite lifetime. If a buyer's browser closes or a worker crashes before releasing, Redis automatically expires the key and frees the seat.
- **A unique owner token** (such as a buyer ID plus a random suffix) identifies *this specific hold attempt* so a holder can verify ownership before releasing.

### Why releasing with `DEL` breaks under latency

Giving a lock a TTL introduces a subtle hazard: a slow worker can lose its lock without knowing it. Suppose Buyer X takes a 300 ms hold on `B7`, stalls for 600 ms, and then calls `DEL hold:gig-7:B7` to clean up:

```text
Buyer X (slow)                  Redis / Buyer Y
SET hold:B7 x-1 NX PX 300 ────▶ OK (X holds B7)
  ... X stalls for 600 ms ...
                                t=300 ms: hold:B7 expires!
                                Y: SET hold:B7 y-1 NX PX 5000
                                OK (Y now holds B7)
DEL hold:B7 ──────────────────▶ deletes Y's hold!
```

Even checking `GET` in Python before calling `DEL` is not safe. If Buyer X calls `GET` at 100 ms (seeing its own token), and a network stall or GC pause delays the reply—or delays the `DEL`—by 800 ms, Buyer X's hold expires and Buyer Y takes the seat *between* X's `GET` and X's `DEL`.

The check and the delete must execute as **one atomic step on Redis**. A two-line Lua script guarantees no other client's command can interleave between `GET` and `DEL`:

```lua
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
```

In `redis-py`, register the script once and call it with the lock key and the caller's token:

```python
release = r.register_script(LUA_RELEASE)
released = release(keys=[f"hold:{seat}"], args=[token]) == 1
```

> [!TIP]
> `redis-py`'s built-in `r.lock(name, timeout=...)` implements this exact pattern under the hood: `SET NX PX` with a unique token to acquire, and an atomic compare-and-delete Lua script to release (raising `LockNotOwnedError` if the lock already expired). Either `register_script` or `r.lock` works here as long as the key is `hold:<seat>`.

## Common traps

- **Acquiring with `SET NX` and no TTL.** An abandoned hold locks the seat forever, and a stalled holder never yields to the next buyer.
- **Releasing with plain `DEL`.** A late release from an expired holder silently destroys the next buyer's active hold.
- **Doing `GET`, comparing in Python, then calling `DEL`.** This passes in fast local runs and fails the moment a reply or process pause stretches past the lock's TTL—which Scene 3 reproduces on purpose.

## Try it

In `main.py`, `hold_seat` currently calls `r.set(f"hold:{seat}", token, nx=True)` with no TTL, and `release_seat` calls `r.delete(f"hold:{seat}")` unconditionally. The harness below them runs four scenes:

1. **Contention (`A12`):** Ten buyers click `A12` simultaneously behind a barrier; whoever acquires the hold books the seat.
2. **Slow holder (`B7`):** Buyer X holds `B7` for 300 ms, takes 600 ms, and releases *after* Buyer Y has acquired `B7`.
3. **Delayed reply (`B8`):** Buyer X holds `B8` for 400 ms and releases at 100 ms, while the lab holds back one Redis reply about `B8` for 800 ms—long enough for X's hold to expire and Y to acquire `B8`.
4. **Abandoned hold (`C3`):** Buyer Z holds `C3` and never calls `release_seat`.

Run the starter first to see scenes 2, 3, and 4 fail. Then update `hold_seat` and `release_seat` (leaving the traffic harness untouched) so that:

1. `hold_seat` sets `hold:<seat>` atomically with `nx=True` and `px=ttl_ms`.
2. `release_seat` deletes `hold:<seat>` only if its stored value still equals `token`, in a single atomic Lua script.
3. One buyer books `A12`, Buyer Y still holds both `B7` and `B8` at the end, and every remaining `hold:*` key (including `C3`) has a TTL.

### What to look for

In the Commands tab, watch Scene 2 (`B7`): Buyer Y's `SET ... NX` succeeds only after X's 300 ms TTL elapses, and X's late release script returns `0` without deleting Y's key. In Scene 3 (`B8`), look for the held command marker: because the check and delete run together on Redis rather than across two round trips, Buyer Y's hold survives. In the Keys tab, `hold:gig-7:B7`, `hold:gig-7:B8`, and `hold:gig-7:C3` all have active TTLs.
