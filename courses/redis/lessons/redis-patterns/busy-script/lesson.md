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

Redis executes commands one at a time, and a script is one command. That is what makes a
script atomic, and it is also its cost: while a script runs, every other client's command
waits. A script that loops over 200,000 fields doesn't just take a while; it stops the
server for that while.

```text
web:  GET GET │ waiting ...... │ BUSY BUSY BUSY │ GET GET
job:          EVAL (0.4 s) ─────────────────────▶ done
              0 ms           100 ms (busy-reply-threshold)
```

Redis doesn't interrupt a running script. After **`busy-reply-threshold`** (5 s by default;
`lua-time-limit` is the old name), it starts answering other clients with an error instead
of making them wait:

```text
BUSY Redis is busy running a script. You can only call
SCRIPT KILL or SHUTDOWN NOSAVE.
```

The script keeps running. `SCRIPT KILL` (or `FUNCTION KILL`) stops it, but only if it
hasn't written anything yet, because Redis can't undo half of a script. Once it has written,
the only way to stop it is `SHUTDOWN NOSAVE`, which throws away every change since the last
save. On this lab, another client got BUSY 1 s into a 3 s script with the threshold at 1 s
(`docs/evidence/atomicity.out`).

### Short steps

A bulk job gives up a little atomicity to keep the server responsive: it does a bounded
amount of work per command. For a hash, **`HSCAN`** walks the fields in batches. Each call
takes a cursor and returns the next one; the walk is over when the cursor comes back as `0`.
Each batch can be updated by a short script, so the batch itself is still atomic:

```lua
-- res[1]: next cursor; res[2]: this batch's fields, values
local res = redis.call('HSCAN', KEYS[1], ARGV[1],
                       'COUNT', ARGV[2])
```

Between two steps, other clients run. The job as a whole is no longer atomic: a reader can
see some prices raised and others not. If that matters, write the new prices to a new key
and switch readers over (or `RENAME` it into place) when the job is done. HSCAN guarantees
that every field present for the whole walk is returned, though a field can be returned more
than once if the hash is resized during the walk; an update that is safe to apply twice, or
a record of what's done, covers that.

### The task

`prices:gig-7` holds 200,000 prices of 4000. `raise_prices` raises each by 10%. While it
runs, a client named `web` reads a page every 5 ms; the lab's `busy-reply-threshold` is
100 ms. Change `raise_prices` so that every price ends at 4400, raised once, and the web
client never gets BUSY.

## Common traps

- **Raising the threshold.** It turns BUSY errors into requests that hang for the same time.
- **One field per round trip.** 200,000 HSETs from Python are short, but take far longer
  than batches; a batch per step keeps both the server and the job fast.
- **Re-applying a batch.** A retried or repeated step raises those prices twice.

## Try it

Run the starter and find the BUSY replies in the Commands tab. Then split the work.

### What to look for

With the starter, the web client's GETs stop for 100 ms, then fail with BUSY until the
script ends. With short steps, the Commands tab shows your EVALSHAs interleaved with the web
client's GETs, and none of them fail.
