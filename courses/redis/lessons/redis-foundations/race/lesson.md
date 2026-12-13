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

Four checkout workers sell tickets at the same time, and each sale adds one to
`tickets:sold`. The code reads the counter, adds one in Python and writes it back. Run
alone it is right. Run in four threads it loses sales: in the evidence run, 4 threads
of 500 increments ended at 677 instead of 2000.

### Where the updates go

Each command is atomic, but the update is three steps with network round trips between
them, and nothing stops another worker from running its own steps in the gaps:

```text
worker 1            worker 2            tickets:sold
GET  -> 41                                   41
                    GET  -> 41               41
SET 42                                       42
                    SET 42                   42   (one sale lost)
```

This is a **read-modify-write race**. It hits counters, stock levels, balances, any
value a client reads, changes and writes back. It does not show up in tests that run
one worker at a time.

### Let Redis do the arithmetic

Redis runs one command at a time, so a single command that reads and writes is never
interleaved with another client's:

| Instead of | Use |
|---|---|
| GET, +n, SET | `INCRBY key n` (`r.incr(key, n)`) returns the new value |
| GET, −n, SET | `DECRBY key n` |
| float arithmetic | `INCRBYFLOAT key 0.5` |
| a counter inside a hash | `HINCRBY event:7 sold 1` |
| "set it if nobody has" | `SET key value NX` |

INCR on a missing key starts from 0. On a value that is not an integer, it fails with
`value is not an integer or out of range` (`INCR` on `"9.99"` in the evidence run).

When an update involves several keys or a decision ("sell only if seats are left"), a
single command is not enough; later lessons use transactions with WATCH and Lua scripts
for that. A counter needs neither.

## Common traps

- **A lock around GET and SET** in your own process: it protects one process, not four
  processes on different machines.
- **Retrying until it looks right.** The lost sale is invisible to the worker that lost
  it.

## Try it

`main.py` runs 4 worker threads that sell 500 tickets each. Change `sell_ticket` so
that `tickets:sold` ends at exactly 2000, and the program's report shows the same
number.

### What to look for

The starter reports 2000 sales and a counter far below it. Yours reports 2000 and 2000,
and the Commands tab shows one command per sale.
