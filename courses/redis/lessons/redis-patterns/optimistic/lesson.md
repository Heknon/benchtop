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

A transfer moves tickets between two accounts, but only if the sender has enough:

```python
have = int(r.get("tickets:u4"))     # 1
if have >= 1:
    r.set("tickets:u4", have - 1)   # another thread did the same
    ...                             # between the GET and the SET
```

With two threads, both read 1, both pass the check, both write 0, and u4 gave away two
tickets it didn't have. `MULTI/EXEC` alone doesn't help: it isolates the writes, but the
read and the decision happened before `MULTI`, on data that may have changed since.

**WATCH** makes the transaction conditional. `WATCH key ...` asks Redis to remember those
keys; if any of them is modified by anyone before your `EXEC`, the `EXEC` does nothing and
returns nil instead of results. This is **optimistic** concurrency: no lock is taken, you
assume nobody interferes, and you find out at `EXEC` time if somebody did.

```text
WATCH tickets:u4 tickets:u2
GET tickets:u4            -> 1
GET tickets:u2            -> 1609
MULTI
SET tickets:u4 0          QUEUED
SET tickets:u2 1610       QUEUED
EXEC                      -> nil   (another client wrote tickets:u2)
```

In redis-py the watched read happens on a pipeline in immediate mode, and an aborted EXEC
raises `redis.WatchError`:

```python
with r.pipeline() as p:
    p.watch("tickets:u4", "tickets:u2")
    have = int(p.get("tickets:u4"))   # runs now, on the watching connection
    p.multi()                         # from here on, commands are queued
    p.set("tickets:u4", have - 1)
    p.execute()                       # WatchError if a watched key changed
```

`WatchError` means "nothing happened, the data moved under you". Under contention it is
not an exception in the everyday sense; it is the expected outcome a good share of the time.
On this lab, an EXEC after another client changed the watched key was aborted and the
transaction not applied (`docs/evidence/atomicity.out`). The right response is to start
again: watch, **read again**, decide again, queue again. redis-py's
`r.transaction(func, *keys)` runs that loop around your `func(pipe)`.

Long loops are a sign of a hot key: every retry is wasted work, and under heavy contention a
Lua script (later lesson) or a single atomic command does better.

### The task

Eleven threads run 430 transfers into u2: 200 of 1 ticket from u1, 200 of 2 from u3, and 30
of 1 from u4, which has only 10 tickets. `transfer` uses WATCH but gives up when `EXEC` is
aborted. Change it so that every transfer that can be applied is applied exactly once, and
the ones that can't (u4's last 20) return False.

## Common traps

- **Giving up on `WatchError`.** Each one is a transfer that silently never happens.
- **Retrying with the values you already read.** Those values are the reason EXEC failed;
  the retry has to read again.
- **Checking the balance outside the watched read.** The check then guards a value that may
  already be gone.

## Try it

Run the starter and compare the balances with the expected ones. Then add the retry loop.

### What to look for

The Commands tab shows aborted EXECs (a nil reply) followed, with the fix, by a new WATCH
and GETs on the same connection. u2 ends at 1610, u4 at 0, and the number of WATCHes is well
above 430.
