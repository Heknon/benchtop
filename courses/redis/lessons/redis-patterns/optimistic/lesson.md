---
title: Check-and-set that gives up
summary: WATCH makes EXEC fail when someone else changed the data you read. That failure is the normal case under contention; retry it, re-reading each time.
kind: code
minutes: 8
stage: failure
concepts: [watch-cas]
assumes: [MULTI/EXEC has no rollback]
sources:
- "target/redis/src/multi.c#watchCommand"
- "target/redis/src/multi.c#touchWatchedKey"
- "target/redis-py/redis/client.py#Pipeline"
- "docs/evidence/atomicity.py"
runtime: {timeout: 30, env: {MALLOC_ARENA_MAX: "2"}}  # threads within the memory limit
redis:
  topology: standalone
  seed:
  - [SET, "tickets:u1", "1000"]
  - [SET, "tickets:u2", "1000"]
  - [SET, "tickets:u3", "1000"]
  - [SET, "tickets:u4", "10"]
checks:
- id: u2
  type: value
  title: "`tickets:u2` received every transfer: 1610"
  key: "tickets:u2"
  equals: 1610
  hint: "Count the EXECs that came back nil (aborted) in the Commands tab. Each one is a transfer that didn't happen."
- id: u1
  type: value
  title: "`tickets:u1` is 800 (200 transfers of 1)"
  key: "tickets:u1"
  equals: 800
- id: u3
  type: value
  title: "`tickets:u3` is 600 (200 transfers of 2)"
  key: "tickets:u3"
  equals: 600
- id: u4
  type: value
  title: "`tickets:u4` gave its 10 tickets and never went below zero"
  key: "tickets:u4"
  equals: 0
  hint: "Three threads move u4's tickets at once. A balance checked outside the watched read can be spent by another thread before your EXEC."
- id: report
  type: report
  title: "410 transfers applied, 20 refused for lack of tickets, none raised"
  json: {applied: 410, refused: 20, raised: 0}
- id: retried
  type: commands
  title: Transfers that lost a race were tried again (more WATCHes than the 430 transfers)
  cmd: WATCH
  count: {min: 431}
  hint: "One WATCH per transfer means no transfer was ever retried. With 11 threads on the same keys, many EXECs are aborted."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "redis-py raises `redis.WatchError` from `execute()` when EXEC was aborted. Nothing was applied: it is safe to start the transfer again."
- "Put WATCH, the reads, the check and MULTI/EXEC inside a loop, and `continue` on `WatchError`. Re-read the balances on every pass: the old values are exactly what changed."
- "`r.transaction(func, 'tickets:u1', 'tickets:u2')` runs `func(pipe)` in that loop for you."
---

Moving tickets from one user to another looks like a two-key update, except you must first check that the sender actually has enough tickets:

```python
have = int(r.get("tickets:u4") or 0)  # reads 1
if have >= 1:
    r.set("tickets:u4", have - 1)     # another thread already spent it!
```

When two threads run this concurrently on a balance of `1`, both read `1`, both pass `have >= 1`, and both write `0`—giving away two tickets from an account that only had one. Wrapping the two `SET`s in `MULTI`/`EXEC` does not fix the race: `MULTI`/`EXEC` isolates the writes, but the `GET` and the `if have >= 1` decision still happened *before* `MULTI`, on data that may already be stale.

### Optimistic concurrency with `WATCH`

**`WATCH`** turns `MULTI`/`EXEC` into a conditional **check-and-set (CAS)** operation. When you run `WATCH key1 key2`, Redis monitors those keys until your `EXEC` arrives. If *any* other client modifies any watched key in the meantime, Redis aborts your `EXEC`, applies none of the queued writes, and returns `nil`:

```text
Thread 1 (u4 -> u2)            Thread 2 (u1 -> u2)
WATCH tickets:u4 tickets:u2
GET tickets:u4 -> 1
GET tickets:u2 -> 1609         SET tickets:u2 1610 (changed)
MULTI
SET tickets:u4 0     (QUEUED)
SET tickets:u2 1610  (QUEUED)
EXEC -> nil (WatchError!)
```

This is **optimistic concurrency control**: instead of locking the keys up front, you assume no one else will modify them, perform your reads and business logic in Python, and let Redis verify that assumption at `EXEC` time.

In `redis-py`, calling `p.watch(...)` switches the pipeline into immediate execution mode so your `p.get(...)` calls return real values right away. Calling `p.multi()` switches back to queued mode, and `p.execute()` raises `redis.WatchError` if `EXEC` returned `nil`:

```python
with r.pipeline() as p:
    while True:
        try:
            p.watch(a, b)               # immediate mode begins
            have = int(p.get(a) or 0)   # executes immediately
            if have < n:
                p.unwatch()
                return False
            p.multi()                   # queued mode begins
            p.set(a, have - n)
            ...
            p.execute()                 # raises WatchError if a or b changed
            return True
        except redis.WatchError:
            continue                    # nothing was applied; re-read and retry
```

Under contention, `WatchError` is **not a failure**—it is the normal conflict signal telling you "someone else committed first, nothing in your transaction ran, try again with the latest balances." On retry, you must loop all the way back to `p.watch(...)` and re-read both keys, because the old values are stale.

> [!TIP]
> `redis-py` also offers a helper, `r.transaction(func, a, b)`, which wraps your callback in this exact `WATCH` / `WatchError` retry loop. Note that if a single key is hammered by dozens of writers, optimistic retries waste round trips; under extreme contention, a Lua script executes the read-check-write in one server-side step with zero retries.

## Common traps

- **Treating `WatchError` as a fatal error and returning `False`.** Every aborted `EXEC` that isn't retried silently drops a legitimate transfer.
- **Retrying `EXEC` without re-reading the watched keys.** Re-queuing the old `have - n` and `other + n` values defeats the whole point of `WATCH` and overwrites the concurrent update.
- **Forgetting `p.unwatch()` when bailing out early.** When `have < n` and you return without calling `EXEC`, calling `p.unwatch()` clears the watched keys before the connection returns to the pool.

## Try it

In `main.py`, 11 threads execute 430 concurrent transfers into `tickets:u2`: 200 transfers of 1 ticket from `u1` (starting at 1,000), 200 transfers of 2 tickets from `u3` (starting at 1,000), and 30 transfers of 1 ticket from `u4` (which only has 10 tickets). Right now, `transfer(src, dst, n)` catches `redis.WatchError`, prints `"giving up"`, and returns `False`, silently dropping contended transfers.

Run the starter first to see how many transfers vanish under contention. Then update `transfer` (leaving the traffic harness below it untouched) so that:

1. On `redis.WatchError`, the loop retries from `p.watch(a, b)` and re-reads both balances.
2. All 410 valid transfers succeed and the 20 insufficient-funds transfers from `u4` return `False`.
3. Final balances are `u1: 800`, `u2: 1610`, `u3: 600`, `u4: 0`, with `applied: 410, refused: 20, raised: 0`.

### What to look for

In the Commands tab, look for `EXEC` rows returning `nil` (aborted due to a concurrent write to `tickets:u2` or `tickets:u4`). With the retry loop in place, each aborted `EXEC` is immediately followed by a fresh `WATCH` and `GET` pair on the same connection, pushing the total `WATCH` count well above 430 while every balance lands on the exact expected total.
