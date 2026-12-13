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

A customer clicks "Pay" once on gigtix and sees two charges on their card. Checking the
logs, the web worker hit a brief 800 ms network stall against Redis, timed out after
500 ms, and retried — even though Redis had already executed the first `INCRBY`.

Every network call has **three** possible outcomes, not two: it succeeded, it failed, or
**you do not know**. A socket timeout is the third outcome. The command may never have
reached Redis, or Redis may have executed it and only the reply was delayed:

```text
Client (500ms timeout)           Redis
   │                               │
   ├── INCRBY wallet:spent 10 ────►│ runs (spent = 10)
   │   (reply delayed 800 ms)      │
   │◄─ 500ms TimeoutError!         │
   │                               │
   ├── retry INCRBY (+10) ────────►│ runs AGAIN (spent = 20!)
   │◄────────────── 20 ────────────┤
```

## How `redis-py` handles timeouts and retries

Always set explicit `socket_timeout` (per-command ceiling) and `socket_connect_timeout`
(TCP handshake ceiling) so a stalled server cannot hang worker threads indefinitely.
Once a timeout fires, `redis-py`'s default retry behavior depends on how you constructed
the client:

| Constructor | Default retry in `redis-py` 8.2 |
|---|---|
| `redis.Redis(host=..., ...)` | `Retry(ExponentialWithJitterBackoff(base=1, cap=10), 3)` — retries up to 3 times, including on `TimeoutError` |
| `redis.Redis.from_url(...)` | `Retry(NoBackoff(), 0)` — no retries; raises immediately |
| `redis.asyncio.Redis(...)` | same as `Redis(...)` |

Retrying a read (`GET`) or an idempotent overwrite (`SET k v`) is safe. Retrying a
non-idempotent write (`INCRBY`, `LPUSH`, `XADD`) doubles the mutation whenever the reply
was lost after execution.

Simply turning retries off does **not** solve the problem either: your code still gets a
`TimeoutError` for a payment that may already have been applied, and returning `False`
misreports a succeeded charge as failed.

## Making a write safe to retry

There are two reliable patterns:

1. **Make the write idempotent with an atomic guard (recommended).** Assign each
   operation a unique `payment_id` and execute a deduplication check plus the mutation in
   one atomic Lua script (`r.register_script(...)`):

   ```python
   APPLY = r.register_script("""
   if redis.call('SET', KEYS[1], '1', 'NX', 'EX', 86400) then
     return redis.call('INCRBY', KEYS[2], ARGV[1])
   end
   return false
   """)
   APPLY(keys=[f"pay:{payment_id}", "wallet:spent"], args=[amount])
   ```

   Because `SET ... NX` succeeds only once for a given `payment_id`, any retry — whether
   from `redis-py`, your own loop, or a client reconnecting after failover — is a harmless
   no-op if the first attempt already landed.

2. **Disable retries on the call and reconcile.** On `TimeoutError`, query whether
   `pay:<payment_id>` exists before deciding whether to re-apply. It requires the same
   unique id, just with more application code.

> [!NOTE]
> `r.register_script(...)` caches the script's SHA-1 and invokes `EVALSHA` (falling back
> to `EVAL` if Redis hasn't seen it yet), so you pay almost zero network overhead per call.

## Common traps

- **Raising `socket_timeout` to hide the stall.** Long timeouts tie up worker threads
  during real outages and still break the moment a pause exceeds the new limit.
- **Disabling retries without reconciliation.** Returning `False` on `TimeoutError` tells
  the caller a payment failed even when Redis actually applied it.
- **Checking `EXISTS` then calling `INCRBY` in two commands.** A timeout between the two
  commands — or two concurrent workers — still opens a race window. Keep the guard and
  mutation atomic inside one script.

## Try it

`main.py` connects with `socket_timeout=0.5` and charges 20 payments of 10 (`pay-0`
through `pay-19`) to `wallet:spent`. During the run, the lab holds one reply for 800 ms,
triggering a timeout and retry that charges one payment twice (`wallet:spent` ends at
`210`).

1. Run the starter and inspect the Commands tab: find the `INCRBY` marked `held 800 ms`
   and the duplicate `INCRBY` immediately after it.
2. Register an atomic Lua script that guards `INCRBY` with `SET pay:<payment_id> 1 NX EX
   86400` so repeating the same `payment_id` never charges twice.
3. Update `charge()` to call the script and retry safely on `TimeoutError` /
   `ConnectionError`, keeping `TIMEOUT = 0.5` intact.

### What to look for

In the Commands tab, the delayed command still shows `held 800 ms` followed by a retry,
but the second execution is a no-op. `wallet:spent` ends at `200`, `socket_timeout=0.5`
remains in the output, and the JSON report prints `{"charged": 20}`.

