---
title: The retry that doubled a write
summary: A timeout does not mean the command failed. Configure timeouts and retries on purpose, and make the write safe to repeat.
kind: code
minutes: 10
stage: failure
concepts: [timeouts-retries, idempotency]
assumes: [One client per process]
sources:
- "target/redis-py/redis/retry.py#Retry"
- "target/redis-py/redis/_defaults.py#DEFAULT_RETRY_COUNT"
- "docs/evidence/client_patterns.py"
- "docs/evidence/engine_spike.py"
runtime: {timeout: 30}
redis:
  topology: standalone
  events:
  # Redis runs the 9th command at once, but its reply arrives 800 ms late: a GC pause, a
  # busy network, a slow failover. Longer than the client's 500 ms socket timeout.
  - {op: hold, node: redis, cmd: "*", skip: 8, ms: 800, count: 1, note: "the reply to one command is held for 800 ms"}
checks:
- id: held
  type: commands
  title: The lab delayed one reply past your timeout
  cmd: "~."
  held: true
  count: {min: 1}
  hint: This check is about the lab, not your program. If it fails, your program sent fewer than nine commands.
- id: once
  type: value
  title: "Each of the 20 payments was charged once: `wallet:spent` is 200"
  key: wallet:spent
  equals: 200
- id: reported
  type: report
  title: Your report says all 20 payments went through
  json: {charged: 20}
  hint: "A payment whose reply timed out may well have been applied. Find out instead of giving up: if repeating it is harmless, just repeat it."
- id: timeout
  type: output
  title: The client keeps its 500 ms socket timeout
  regex: "socket_timeout=0.5"
  hint: "Don't make the problem go away by waiting longer: print the timeout you configured, as the starter does."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Look at the Commands tab: the held command shows `held 800 ms`, and the same command appears again right after it. Who sent it twice?"
- "`redis.Redis(...)` retries a command that timed out (`retry` defaults to `Retry(ExponentialWithJitterBackoff(), 3)` in redis-py 8). The first copy already ran."
- "Make each payment idempotent: record its id and apply the amount in one atomic step that does nothing the second time. A short Lua script with `SET pay:<id> 1 NX` and `INCRBY` does it."
- "`r.register_script(...)` returns a callable that runs the script by its SHA and loads it if Redis doesn't have it yet."
---

Every network call has three outcomes, not two: it worked, it failed, or **you don't
know**. A socket timeout is the third. The command may never have reached Redis, or Redis
may have run it and the reply was slow. redis-py treats a timeout as worth retrying, so a
write that already happened can happen again.

| Client | Default retry in redis-py 8.2 |
|---|---|
| `redis.Redis(host=..., ...)` | `Retry(ExponentialWithJitterBackoff(base=1, cap=10), 3)`: up to 3 more attempts, also on `TimeoutError` |
| `redis.Redis.from_url(...)` | no retry (`Retry(NoBackoff(), 0)`): a timeout raises at once |
| `redis.asyncio.Redis(...)` | as `Redis()` |

For reads, retrying is what you want. For `INCRBY`, `LPUSH`, `XADD` or anything that is not
idempotent, it doubles the write when the reply, not the command, was lost. Turning
retries off doesn't fix it either: then your program sees `TimeoutError` for a payment
that went through, and has to decide on its own.

### Two safe designs

1. **Make the write idempotent**, so a repeat is harmless: give each operation an id and
   apply it once, atomically.

   ```python
   APPLY = r.register_script("""
   if redis.call('SET', KEYS[1], '1', 'NX', 'EX', 86400) then
     return redis.call('INCRBY', KEYS[2], ARGV[1])
   end
   return false
   """)
   APPLY(keys=[f"pay:{payment_id}", "wallet:spent"], args=[amount])
   ```

   Retries (redis-py's or yours) are now safe, and so is the client that reconnects after
   a failover and sends the command again.

2. **Turn retries off for that call and reconcile**: on a timeout, read back what Redis
   holds (was `pay:<id>` recorded?) before deciding. More code, same idea: the operation
   needs an id you can look up.

Timeouts themselves are a decision too: `socket_timeout` bounds how long one command may
take, `socket_connect_timeout` how long a connection attempt may take. Without them a
stuck server stalls your process for as long as the OS keeps the socket open.

### The task

`main.py` charges 20 payments of 10 to `wallet:spent`, with a 500 ms socket timeout.
During the run the lab holds one reply for 800 ms. Today the result is wrong: one payment
is charged twice. Change the program so that:

- every payment is applied exactly once (`wallet:spent` ends at 200),
- the program still reports `{"charged": 20}`: a payment that timed out must not be
  reported as failed if it went through,
- the 500 ms timeout stays.

### What to notice in the results

The **Commands** tab marks the held reply (`held 800 ms`). With the starter, the same
`INCRBY` appears twice in a row on the same connection. With your fix, the repeat is
there too, and does nothing.
