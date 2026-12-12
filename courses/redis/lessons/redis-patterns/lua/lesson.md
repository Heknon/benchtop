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

Taking seats is a read and two writes that must happen together: check that enough are
left, record the buyer, decrement. A **Lua script** does it on the server, and Redis runs a
script from start to end without running any other client's command in between. Unlike
`WATCH`, nothing is retried; unlike `MULTI`, the script can decide based on what it reads.

```lua
local left = tonumber(redis.call('GET', KEYS[1]) or '0')
local n = tonumber(ARGV[2])
if left < n then return -1 end
redis.call('HSET', KEYS[2], ARGV[1], n)
return redis.call('DECRBY', KEYS[1], n)
```

`EVAL <script> <numkeys> <keys...> <args...>` runs it. **KEYS** are the key names the
script touches; **ARGV** are the other values. The split matters: in a cluster, Redis sends
the call to the node that owns the declared keys and refuses a script whose keys live on
different nodes. A script that builds key names inside itself, or declares 0 keys, works on
one server and breaks on the first cluster.

### The script cache

Sending the full script on every call is wasteful, so Redis caches scripts by their SHA1
digest: `SCRIPT LOAD` stores one and returns the SHA, and `EVALSHA <sha> ...` runs it. The
cache is **not** data. It is emptied by `SCRIPT FLUSH`, lost when the server restarts, and
a replica promoted by a failover may not have the scripts the old primary had. After that,
every `EVALSHA` fails:

```text
EVALSHA 3a9f...e1 2 seats:gig-7 buyers:gig-7 fan31 2
(error) NOSCRIPT No matching script. Please use EVAL.
```

A program that loads its scripts once at startup and uses the SHA for ever works until the
first restart, and then fails every call until it is restarted itself. On this lab, an
EVALSHA after SCRIPT FLUSH raised `NoScriptError` (`docs/evidence/atomicity.out`).

Two ways out:

- **`register_script`.** redis-py's `r.register_script(source)` returns a callable that
  sends EVALSHA and, on NOSCRIPT, loads the script and retries. One extra round trip after a
  flush, then normal.
- **Functions.** `FUNCTION LOAD` stores a library of named functions that Redis treats as
  data: they are persisted with the dataset, replicated to replicas, and untouched by
  `SCRIPT FLUSH`. You call them by name with `FCALL <name> <numkeys> ...`, and load them
  with `REPLACE` at deploy time.

```python
r.function_load("""#!lua name=gigs
redis.register_function('take_seats', function(keys, args)
  ...the same body, with keys[1], keys[2], args[1], args[2]
end)""", replace=True)
r.fcall("take_seats", 2, "seats:gig-7", "buyers:gig-7", "fan7", 2)
```

### The task

`main.py` lets 60 buyers take 2 seats each from 100. After the 30th, a separate client
named `ops` runs `SCRIPT FLUSH`. The starter loads its script once and calls it by SHA, and
its script names its keys inside the code. Change `take_seats` so that:

- every call succeeds, before and after the flush: 50 buyers get seats, 10 find them sold
  out, nothing raises,
- each call declares the keys it touches (`seats:gig-7` and `buyers:gig-7`) in KEYS.

## Common traps

- **Catching `NoScriptError` and giving up.** Every purchase after a restart fails.
- **Keys inside the script.** Invisible on one server, refused in a cluster.
- **Loading the function on every call.** It works, but each `FUNCTION LOAD` recompiles the
  library and replicates it; load once, at startup or deploy.

## Try it

Run the starter, find the `SCRIPT FLUSH` in the Commands tab and read the EVALSHA replies
after it. Then make the change.

### What to look for

With `register_script`, the first EVALSHA after the flush shows NOSCRIPT, followed by a
`SCRIPT LOAD` and a successful EVALSHA, and the second argument of each call is 2. With a
function, the flush changes nothing: every FCALL succeeds.
