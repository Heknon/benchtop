---
title: Scripts and the script cache
summary: EVALSHA fails with NOSCRIPT once Redis forgets a script, after a restart, a failover or a flush. Call scripts in a way that reloads them, or load a function, and pass every key in KEYS.
kind: code
minutes: 9
stage: failure
concepts: [lua-scripts, script-cache, functions]
assumes: [MULTI/EXEC has no rollback]
sources:
- "target/redis/src/eval.c#evalGenericCommand"
- "target/redis/src/functions.c#functionLoadCommand"
- "target/redis-py/redis/commands/core.py#Script"
- "docs/evidence/atomicity.py"
runtime: {timeout: 20}
redis:
  topology: standalone
  seed:
  - [SET, "seats:gig-7", "100"]
checks:
- id: seats
  type: value
  title: "All 100 seats were taken: `seats:gig-7` is 0"
  key: "seats:gig-7"
  equals: 0
  hint: "How many calls failed after the 30th? Each one is a buyer who got an error instead of seats."
- id: buyers
  type: value
  title: "`buyers:gig-7` lists the 50 buyers who got seats"
  key: "buyers:gig-7"
  length: 50
- id: report
  type: report
  title: "50 buyers took seats, 10 found them sold out, no call raised"
  json: {took: 50, sold_out: 10, errors: 0}
  hint: "`NoScriptError: No matching script` means Redis no longer has that SHA. It is not a reason to fail the purchase."
- id: after-flush
  type: commands
  title: Every one of the 60 purchases ran its script successfully, before and after the flush
  cmd: [EVALSHA, EVAL, FCALL]
  err: none
  count: {min: 60}
- id: keys
  type: commands
  title: Every call passed the keys it touches in KEYS
  cmd: [EVALSHA, EVAL, FCALL]
  args: [null, "~^[1-9][0-9]*$"]
  count: {min: 60}
  fail: "Some script calls declared 0 keys: the script reaches keys it wasn't given."
  hint: "The second argument of EVALSHA, EVAL and FCALL is the number of keys. Keys named inside the script work on one server and break in a cluster, where Redis routes a call by its declared keys."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Read the Commands tab after the `SCRIPT FLUSH` from client `ops`: every EVALSHA after it returns `NOSCRIPT`."
- "`r.register_script(source)` returns a callable that sends EVALSHA and, on NOSCRIPT, loads the script and tries again. Or load a function once with `r.function_load(...)` and call it with `r.fcall(...)`: functions survive SCRIPT FLUSH."
- "Pass the two keys as KEYS (`keys=['seats:gig-7', 'buyers:gig-7']`) and use `KEYS[1]` and `KEYS[2]` in the script."
---

Reserving seats requires a read-decide-write sequence: check if enough seats remain in `seats:gig-7`, record the buyer in `buyers:gig-7`, and decrement the remaining count. A **Lua script** runs that entire sequence inside Redis without interleaving any other client's command. Unlike `MULTI`/`EXEC`, Lua can branch on what it reads; unlike `WATCH`, it finishes in one round trip with zero retries under heavy contention.

```lua
local left = tonumber(redis.call('GET', KEYS[1]) or '0')
local n = tonumber(ARGV[2])
if left < n then return -1 end
redis.call('HSET', KEYS[2], ARGV[1], n)
return redis.call('DECRBY', KEYS[1], n)
```

### Always declare keys in `KEYS`, never hardcode them

Every script invocation splits its inputs into **`KEYS`** (every Redis key the script reads or writes) and **`ARGV`** (all other parameters like buyer names or quantities). That separation is not just style: in Redis Cluster, Redis inspects the declared `KEYS` array before running the script to route the call to the owning shard and verify all keys live in the same hash slot. A script that hardcodes `'seats:gig-7'` inside Lua and passes `numkeys = 0` works quietly on a single node and breaks the day you move to a cluster.

### Why `SCRIPT LOAD` + `EVALSHA` breaks after restarts and failovers

Sending full Lua source code on every `EVAL` wastes network bandwidth, so Redis caches compiled scripts in memory keyed by their SHA1 digest: `SCRIPT LOAD` returns the SHA, and `EVALSHA <sha> <numkeys> ...` invokes it.

The catch is that **the script cache is ephemeral—it is not part of your persisted data**. It is wiped whenever Redis restarts, whenever an operator runs `SCRIPT FLUSH`, or when a failover promotes a replica that never received the script. The next `EVALSHA` fails with `NOSCRIPT`:

```text
App                       Redis
SCRIPT LOAD <src> ──────▶ caches script, returns <sha>
EVALSHA <sha> 2 ... ────▶ OK (cache hit)
                          [restart / failover / SCRIPT FLUSH]
EVALSHA <sha> 2 ... ────▶ (error) NOSCRIPT No matching script
```

An application that calls `r.script_load(...)` once at startup and stores the SHA in a global variable will work fine for weeks—and then fail every single request after the first Redis failover until you restart the app servers.

### Two resilient ways to run server-side Lua

1. **`r.register_script(source)` (auto-reloading `EVALSHA`).** `redis-py`'s `Script` helper sends `EVALSHA` by default; if Redis replies `NOSCRIPT`, it automatically reloads the script with `SCRIPT LOAD` (or `EVAL`) and retries transparently. One extra round trip after a flush, then back to cached `EVALSHA`:

```python
take = r.register_script(LUA_SOURCE)
left = take(keys=["seats:gig-7", "buyers:gig-7"], args=[buyer, n])
```

2. **Redis Functions (`FUNCTION LOAD` + `FCALL`).** Unlike the ephemeral script cache, Redis Functions are stored as first-class database state: they are persisted to disk (RDB/AOF), replicated to replicas, and unaffected by `SCRIPT FLUSH`. Load the library once at startup or deploy with `replace=True`, then invoke by name:

```python
r.function_load("""#!lua name=gigs
redis.register_function('take_seats', function(keys, args)
  -- uses keys[1], keys[2], args[1], args[2]
end)""", replace=True)
left = r.fcall("take_seats", 2, "seats:gig-7", "buyers:gig-7", buyer, n)
```

> [!TIP]
> Use `register_script` when you want zero deploy-time setup and self-healing `EVALSHA` from application code. Use Redis Functions when you want versioned, replicated server-side libraries shared across multiple services.

## Common traps

- **Calling `r.script_load()` once at startup and `r.evalsha()` directly.** Every call after a failover, restart, or `SCRIPT FLUSH` raises `redis.NoScriptError`.
- **Hardcoding key names inside Lua and passing `0` keys.** Passes on standalone Redis, breaks routing and ACL key checks in Redis Cluster.
- **Calling `r.function_load()` inside the per-request hot path.** Recompiling and replicating a library on every request adds heavy overhead; load functions once at startup or deploy time.

## Try it

In `main.py`, 60 buyers attempt to take 2 seats each from `seats:gig-7` (which starts at `100`). Right after the 30th buyer, a separate `ops` client runs `SCRIPT FLUSH`. In the starter code, `TAKE_SCRIPT` hardcodes `'seats:gig-7'` and `'buyers:gig-7'`, loads once into `TAKE_SHA`, and calls `r.evalsha(TAKE_SHA, 0, buyer, n)`—so buyers 30 through 59 all fail with `NoScriptError`.

Run the starter first and watch the errors start at buyer 30. Then update the script and `take_seats(buyer, n)` (leaving the traffic harness below it untouched) using either `r.register_script(...)` or `r.function_load(...)` + `r.fcall(...)` so that:

1. All 60 calls succeed before and after `SCRIPT FLUSH` (`took: 50, sold_out: 10, errors: 0`, `seats:gig-7` at `0`, `buyers:gig-7` with 50 entries).
2. Every script or function call declares `seats:gig-7` and `buyers:gig-7` in `KEYS` (never hardcoded inside Lua with `numkeys = 0`).

### What to look for

In the Commands tab, find `SCRIPT FLUSH` from client `ops`. With `register_script`, the very next `EVALSHA` returns `NOSCRIPT`, immediately followed by an automatic `SCRIPT LOAD` (or `EVAL`) and a successful retry—and every call's second argument (`numkeys`) is `2`. With Redis Functions, `SCRIPT FLUSH` has no effect at all and all 60 `FCALL`s succeed straight through.
