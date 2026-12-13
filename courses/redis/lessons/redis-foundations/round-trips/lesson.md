---
title: The page that made 200 round trips
summary: A home page sends 200 reads one after another and is slow over a 2 ms link. Batch them in a pipeline.
kind: code
minutes: 8
stage: failure
concepts: [pipelining-rtt]
assumes: [One client per process]
sources:
- "target/redis-py/redis/client.py#Pipeline"
- "docs/evidence/basics.py"
runtime: {timeout: 30}
redis:
  topology: standalone
  seed:
  - [HSET, "event:0", name, "Blue Note Trio 0", venue, "Hall 0"]
  - [HSET, "event:1", name, "Fado Night 1", venue, "Hall 1"]
  - [HSET, "event:2", name, "Late Jazz Session 2", venue, "Hall 2"]
  - [HSET, "event:3", name, "Swing Orchestra 3", venue, "Hall 3"]
  - [HSET, "event:4", name, "Piano Bar 4", venue, "Hall 4"]
  - [HSET, "event:5", name, "Brass Band 5", venue, "Hall 0"]
  - [HSET, "event:6", name, "Choir Live 6", venue, "Hall 1"]
  - [HSET, "event:7", name, "Indie Night 7", venue, "Hall 2"]
  - [HSET, "event:8", name, "Blue Note Trio 8", venue, "Hall 3"]
  - [HSET, "event:9", name, "Fado Night 9", venue, "Hall 4"]
  - [HSET, "event:10", name, "Late Jazz Session 10", venue, "Hall 0"]
  - [HSET, "event:11", name, "Swing Orchestra 11", venue, "Hall 1"]
  - [HSET, "event:12", name, "Piano Bar 12", venue, "Hall 2"]
  - [HSET, "event:13", name, "Brass Band 13", venue, "Hall 3"]
  - [HSET, "event:14", name, "Choir Live 14", venue, "Hall 4"]
  - [HSET, "event:15", name, "Indie Night 15", venue, "Hall 0"]
  - [HSET, "event:16", name, "Blue Note Trio 16", venue, "Hall 1"]
  - [HSET, "event:17", name, "Fado Night 17", venue, "Hall 2"]
  - [HSET, "event:18", name, "Late Jazz Session 18", venue, "Hall 3"]
  - [HSET, "event:19", name, "Swing Orchestra 19", venue, "Hall 4"]
  - [HSET, "event:20", name, "Piano Bar 20", venue, "Hall 0"]
  - [HSET, "event:21", name, "Brass Band 21", venue, "Hall 1"]
  - [HSET, "event:22", name, "Choir Live 22", venue, "Hall 2"]
  - [HSET, "event:23", name, "Indie Night 23", venue, "Hall 3"]
  - [HSET, "event:24", name, "Blue Note Trio 24", venue, "Hall 4"]
  - [HSET, "event:25", name, "Fado Night 25", venue, "Hall 0"]
  - [HSET, "event:26", name, "Late Jazz Session 26", venue, "Hall 1"]
  - [HSET, "event:27", name, "Swing Orchestra 27", venue, "Hall 2"]
  - [HSET, "event:28", name, "Piano Bar 28", venue, "Hall 3"]
  - [HSET, "event:29", name, "Brass Band 29", venue, "Hall 4"]
  - [HSET, "event:30", name, "Choir Live 30", venue, "Hall 0"]
  - [HSET, "event:31", name, "Indie Night 31", venue, "Hall 1"]
  - [HSET, "event:32", name, "Blue Note Trio 32", venue, "Hall 2"]
  - [HSET, "event:33", name, "Fado Night 33", venue, "Hall 3"]
  - [HSET, "event:34", name, "Late Jazz Session 34", venue, "Hall 4"]
  - [HSET, "event:35", name, "Swing Orchestra 35", venue, "Hall 0"]
  - [HSET, "event:36", name, "Piano Bar 36", venue, "Hall 1"]
  - [HSET, "event:37", name, "Brass Band 37", venue, "Hall 2"]
  - [HSET, "event:38", name, "Choir Live 38", venue, "Hall 3"]
  - [HSET, "event:39", name, "Indie Night 39", venue, "Hall 4"]
  - {gen: strings, pattern: "seats:{i}", value: "{i}", count: 40}
  - {gen: strings, pattern: "price:{i}", value: "35", count: 40}
  - {gen: zset, key: trending, member: "event:{i}", count: 40}
  - [SADD, "favourites:ana", "event:3", "event:8"]
  events:
  # Every packet between the program and Redis takes 2 ms each way, as between two availability zones.
  - {op: delay, node: redis, ms: 2, note: "the link to Redis adds 2 ms each way"}
checks:
- id: round-trips
  type: round_trips
  title: The page's reads took at most 10 round trips
  max: 10
  hint: A round trip is one wait for the network. Send many commands before reading any reply.
- id: fast
  type: duration
  title: The program finished within 1 s
  max_s: 1.0
- id: report
  type: report
  title: The page still shows every card correctly
  json: {events: 40, seats: 780, favourites: 2}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Look at the Commands tab: each command is its own round trip, and each costs at least 4 ms on this link."
- "`pipe = r.pipeline(transaction=False)`, then call the same methods on `pipe`, then `pipe.execute()` returns every reply in order."
- "None of these reads depends on another's answer, so they can all go in one batch."
---

The home page of a ticketing site renders 40 event cards. For each card, the code reads
five pieces of data from Redis — event details (`HGETALL`), seats left (`GET`), price
(`GET`), trending score (`ZSCORE`), and whether the user favourited it (`SISMEMBER`) —
200 commands in total. On a laptop with Redis on `localhost`, the page renders in
20 ms. In production, with Redis in another availability zone 2 ms away, the exact same
code takes nearly a full second.

### Why waiting on the network dominates

Redis executes each of those reads in a few microseconds. What burns the clock is the
**network round-trip time (RTT)**: your app sends one command, waits for the packet to
reach Redis and the reply to travel back, and only then sends the next command.

With 2 ms of latency each way, every round trip costs at least 4 ms. Multiply that by
200 sequential commands and you spend 800 ms doing nothing but waiting on the wire. Over
a 2 ms link, 200 sequential commands can take well over half a second, while sending
all 200 in a single batch finishes in under 10 ms:

```text
  one at a time               pipelined
  cmd 1 ->                    cmd 1, cmd 2, ... cmd 200 ->
        <- reply 1                  <- reply 1 ... reply 200
  cmd 2 ->
        <- reply 2            (1 round trip for 200 commands)
  ... 200 round trips
```

### Batching commands with a pipeline

A **pipeline** buffers commands on the client and flushes them to Redis in a single
network write. Redis executes them in order and sends all replies back together, which
`pipe.execute()` returns as a Python list in the exact order you queued them:

```python
pipe = r.pipeline(transaction=False)
pipe.get("seats:3")
pipe.hgetall("event:3")
seats, event = pipe.execute()   # replies match queued order
```

Notice `transaction=False`. By default (`transaction=True`), `redis-py` wraps the batch
in `MULTI`/`EXEC` so no other client's commands can interleave with yours. That
guarantees atomicity when you need it, but it is **not** what makes pipelining fast.
For independent reads, `transaction=False` avoids unnecessary `MULTI`/`EXEC` overhead;
just remember that a plain pipeline is not atomic, so other clients' commands may run
between yours.

Pipelining works whenever commands don't depend on each other's replies. If step 2 needs
an ID returned by step 1, use two pipelines — one round trip per step instead of one
per item. When all reads are plain strings, multi-key commands like
`MGET seats:0 seats:1 ...` also collapse many lookups into one command.

## Common traps

- **Creating a pipeline inside the loop.** Building and executing a 5-command pipeline
  for each of the 40 cards still takes 40 round trips instead of 1.
- **Calling `pipe.execute()` inside the loop.** Queue every card's commands in the loop
  first, then call `pipe.execute()` once after the loop finishes and slice the flat
  reply list into groups of 5.

## Try it

This lab adds 2 ms of network delay each way between `main.py` and Redis. Currently,
`render_home()` loops over `EVENT_IDS` (`range(40)`) and makes 5 separate Redis calls
per card (200 round trips).

Refactor `render_home()` to batch those reads with a pipeline so that all 200 reads
complete in at most 10 round trips and the program finishes in under 1 second, returning
the exact same card list and JSON summary.

### What to look for

The starter prints a render time around a second; your pipelined version should drop to
a few milliseconds. In the **Commands** tab, all 200 reads should share a single batch
number.

