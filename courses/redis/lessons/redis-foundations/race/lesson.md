---
title: The counter that lost updates
summary: Four workers count ticket sales with GET and SET and the total comes out low. Make the update atomic.
kind: code
minutes: 8
stage: failure
concepts: [atomic-commands]
assumes: [Your first keys]
sources:
- "target/redis/src/t_string.c#incrbyCommand"
- "docs/evidence/basics.py"
runtime: {timeout: 40}
redis:
  topology: standalone
checks:
- id: total
  type: value
  title: "`tickets:sold` is 2000, one per sale"
  key: "tickets:sold"
  equals: 2000
  hint: Compare the counter with the number of sales the workers made.
- id: no-set
  type: commands
  title: The counter is never overwritten with a value computed in Python
  cmd: [SET, GETSET]
  args: ["tickets:sold"]
  count: {max: 0}
  fail: Your program wrote `tickets:sold` with SET, from a value it read earlier.
  hint: Between your read and your write, another worker may have written.
- id: report
  type: report
  title: Your report matches the counter
  compare: {counter: {key: "tickets:sold"}}
  json: {sales: 2000, counter: 2000}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Run the starter: how many sales were made, and what does the counter say?"
- "In the Commands tab, find two GETs of `tickets:sold` from different connections before either SET. What did both of them write?"
- "Redis has a command that adds to a number stored at a key and returns the new value, in one step."
---

Four checkout workers sell tickets at the same time, and each sale bumps `tickets:sold`
by one. The code reads the counter with `GET`, adds `1` in Python, and writes the new
total back with `SET`. Run it in a single-threaded unit test and the total is always
exact. Run it with four concurrent workers selling 500 tickets each, and hundreds of
sales vanish — ending at something like 677 instead of 2,000.

### Where the lost updates go

Every individual Redis command is atomic, but `GET` -> add in Python -> `SET` is **two
separate commands** with network round trips and application code in between. Nothing
stops another worker from reading the same stale value in that gap:

```text
  worker 1          worker 2          tickets:sold
  GET  -> 41                               41
                    GET  -> 41             41
  SET 42                                   42
                    SET 42                 42  (1 sale lost!)
```

Both workers read `41`, both compute `42`, and both succeed with no error — silently
dropping a sale. This is a **read-modify-write race**. It hits counters, inventory
counts, rate limits, and balances, and it stays completely hidden in single-threaded
tests.

### Push the update into a single atomic command

Because Redis runs one command at a time on its main loop, a single command that reads,
computes, and writes can never be interleaved with another client's work:

| Instead of | Atomic Redis command |
|---|---|
| `GET`, `+ n`, `SET` | `INCRBY key n` (`r.incr(key, n)`) — returns new int |
| `GET`, `- n`, `SET` | `DECRBY key n` (`r.decr(key, n)`) |
| Float increment | `INCRBYFLOAT key 0.5` (`r.incrbyfloat(key, 0.5)`) |
| Counter inside a hash | `HINCRBY event:7 sold 1` (`r.hincrby(...)`) |
| Set only if absent | `SET key val NX` (`r.set(key, val, nx=True)`) |

```python
new_total = r.incr("orders:today")     # missing key starts at 0 -> returns 1
```

Two details to keep in mind:

- `INCR` on a missing key initializes it to `0` and returns `1`.
- `INCR` on a value that cannot be parsed as a 64-bit integer (such as `"9.99"`) raises
  `redis.ResponseError: value is not an integer or out of range`.

When an update spans multiple keys or requires conditional logic ("decrement seats only
if seats > 0"), a single command isn't enough — later lessons cover optimistic locking
with `WATCH` and Lua scripts for that. For a counter, a single atomic command is faster
and simpler than either.

## Common traps

- **Adding a `threading.Lock` around `GET` and `SET`.** A Python lock only coordinates
  threads inside one process. As soon as you run two containers or servers, they race
  again.
- **Expecting an error when an update is lost.** Neither `GET` nor `SET` fails during a
  read-modify-write race; the overwrite is completely silent.

## Try it

`main.py` spawns 4 worker threads that each call `sell_ticket()` 500 times (2,000 sales
total). Right now, `sell_ticket()` reads `tickets:sold` with `r.get(...)`, adds `1`,
and writes it back with `r.set(...)`.

Update `sell_ticket()` so every sale updates `tickets:sold` atomically without using
`SET`, leaving `tickets:sold` at exactly `2000` and the JSON report at
`{"sales": 2000, "counter": 2000}`.

### What to look for

The starter prints `2000` sales alongside a much lower counter, and the **Commands**
tab shows interleaved `GET` and `SET` pairs. Your fixed version prints `2000` for both
and sends one atomic command per sale.

