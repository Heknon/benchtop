---
title: A script that stops the server
summary: Redis runs one script at a time and nothing else meanwhile. Split a bulk update into short steps so other clients keep being served.
kind: code
minutes: 7
stage: failure
concepts: [long-scripts]
assumes: [Scripts and the script cache]
sources:
- "target/redis/src/script.c#scriptKill"
- "target/redis/redis.conf:1603"
- "target/redis/src/t_hash.c#hscanCommand"
- "docs/evidence/atomicity.py"
runtime: {timeout: 30, env: {MALLOC_ARENA_MAX: "2"}}  # threads within the memory limit
redis:
  topology: standalone
  # 100 ms instead of the default 5 s, so a short lab run shows what production sees.
  config: {busy-reply-threshold: 100}
  seed:
  - {gen: hash, key: "prices:gig-7", count: 200000, value: "4000"}
  - [SET, "event:7:title", "Velvet Static"]
checks:
- id: busy
  type: commands
  title: The web client never got a BUSY reply
  cmd: GET
  client: web
  err: "^BUSY"
  count: {max: 0}
  fail: "The web client got BUSY replies while your update ran: for that long, Redis served nobody else."
  hint: "Find the first BUSY in the Commands tab and look at what your program was running at that moment, and for how long."
- id: short-steps
  type: slowlog
  title: No script ran for 50 ms or more
  cmd: EVAL
  min_us: 50000
  count: {max: 0}
  hint: "While a script runs, every other client waits; a higher `busy-reply-threshold` only turns the BUSY errors into requests that hang. Make each step short."
- id: batched
  type: round_trips
  title: The update went in batches, not one round trip per field
  client: ""
  max: 2000
  hint: "One command per field is 200,000 round trips; HSCAN gives you about 1000 fields per call, so write them back together."
- id: web-ran
  type: commands
  title: The web client kept reading throughout the update
  cmd: GET
  client: web
  err: none
  count: {min: 40}
- id: first
  type: value
  title: "`prices:gig-7` field f0 went from 4000 to 4400"
  key: "prices:gig-7"
  field: f0
  equals: 4400
- id: last
  type: value
  title: "Field f199999 went from 4000 to 4400"
  key: "prices:gig-7"
  field: f199999
  equals: 4400
- id: all
  type: report
  title: "All 200,000 prices were raised once"
  json: {updated: 200000, fields: 200000}
  hint: "A price at 4840 was raised twice; at 4000, never."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "The starter's script reads and rewrites 200,000 fields in one call, about 0.4 s on this lab. Every other client waits, then gets BUSY."
- "Do the work in steps that each take a millisecond or two: `HSCAN prices:gig-7 <cursor> COUNT 1000`, update those fields, repeat until the cursor is 0."
- "The step can be a script itself: it runs HSCAN with the cursor you pass in ARGV, HSETs the fields it got, and returns the next cursor."
---

Redis processes commands on a single main thread, and an entire Lua script executes as one indivisible command. That single-threaded execution is what gives Lua scripts atomic read-decide-write guarantees—and it is also their sharpest footgun. While a script loops over 200,000 hash fields, Redis cannot run a single `GET`, `SET`, or health check for any other client.

```text
web:  GET GET │ waiting ...... │ BUSY BUSY BUSY │ GET GET
job:          EVAL (400 ms) ────────────────────▶ done
              0 ms           100 ms (busy-reply-threshold)
```

Redis does not preempt a running script. Instead, once a script runs longer than **`busy-reply-threshold`** (5 seconds by default; configured to 100 ms in this lab), Redis starts rejecting other clients with an error so they do not hang indefinitely:

```text
BUSY Redis is busy running a script. You can only call
SCRIPT KILL or SHUTDOWN NOSAVE.
```

Worse, once a runaway script has performed even a single write, `SCRIPT KILL` (or `FUNCTION KILL`) refuses to terminate it because Redis cannot roll back a half-finished script. At that point, your only choices are waiting for it to finish or running `SHUTDOWN NOSAVE`, which discards every in-memory change since the last snapshot.

### Trading whole-job atomicity for responsiveness with `HSCAN`

To keep Redis responsive during a bulk update, break the work into **bounded batches** that each finish in a couple of milliseconds. Between batches, the event loop serves normal traffic so web requests never stall or see `BUSY`:

```text
web:  GET │ GET │ GET │ GET │ GET │ GET  (never blocked!)
job:    [HSCAN 1000] [HSCAN 1000] [HSCAN 1000] ... cursor=0
        ~2 ms each   ~2 ms each   ~2 ms each
```

For a large hash, **`HSCAN`** iterates incrementally using a cursor: start at `"0"`, ask for `COUNT 1000` fields per call, and stop when `HSCAN` returns cursor `"0"` again. Putting one `HSCAN` + batch `HSET` inside a short Lua script keeps each batch fast (one round trip per ~1,000 fields instead of 200,000 round trips) while keeping every individual `EVALSHA` well under 50 ms:

```lua
local res = redis.call('HSCAN', KEYS[1], ARGV[1], 'COUNT', ARGV[2])
local kv = res[2]
for i = 1, #kv, 2 do
  -- update kv[i] from kv[i + 1]
end
return res[1]  -- next cursor ("0" when done)
```

In Python, loop until the script returns `"0"`:

```python
cursor = "0"
while True:
    cursor = step_script(keys=["prices:gig-7"], args=[cursor, 1000])
    if cursor == "0":
        break
```

> [!NOTE]
> Splitting a bulk job gives up whole-job atomicity: while the scan is halfway through, readers can see some prices updated and others not. When you need an atomic cutover across 200,000 entries, build the updated hash under a temporary key in batches and swap it into place with `RENAME` at the end. Also note that `HSCAN` can occasionally return a field twice if the hash resizes mid-scan—a non-idempotent update like `× 1.1` should track visited fields or write to a new key in production.

## Common traps

- **Raising `busy-reply-threshold`.** A higher threshold only hides the `BUSY` errors while web requests still freeze for the entire duration of the script.
- **Updating one field per round trip from Python.** Sending 200,000 individual `HSET` calls keeps each command short, but 200,000 network round trips make the job orders of magnitude slower than batching ~1,000 fields per step.
- **Re-applying a batch.** If a cursor step is accidentally re-run, those prices get raised by 10% twice (`4000 → 4400 → 4840`).

## Try it

In `main.py`, `prices:gig-7` is seeded with 200,000 fields all set to `"4000"`, and `busy-reply-threshold` is set to `100` ms. While `raise_prices()` runs, a background `web` client calls `GET event:7:title` every 5 ms. Right now, `RAISE_ALL` runs `HGETALL` and updates all 200,000 fields in a single Lua script, blocking Redis for hundreds of milliseconds and triggering `BUSY` errors on `web`.

Run the starter first to see `web` hit `BUSY` replies and high latency. Then replace `RAISE_ALL` / `raise_prices()` (leaving the `web` traffic harness untouched) with a batched `HSCAN` loop so that:

1. Every one of the 200,000 prices in `prices:gig-7` is raised once from `4000` to `4400`.
2. No single script execution takes 50 ms or more, and the `web` client gets zero `BUSY` replies.
3. The update runs in batches (under 2,000 total round trips), not one command per field.

### What to look for

In the starter run, `web`'s `GET`s stall for 100 ms and then fail with `BUSY` until `RAISE_ALL` finishes. After splitting into `HSCAN ... COUNT 1000` batches, the Commands tab shows your short `EVALSHA` calls cleanly interleaved with `web`'s `GET event:7:title` calls, slowest page read drops to a few milliseconds, `busy` is `0`, and all 200,000 fields equal `4400`.
