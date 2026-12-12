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

The home page of a ticketing site shows 40 event cards. For each card the code reads
the event, its seats left, its price, its trending score and whether the user marked it
as a favourite: five commands, 200 in all. On a laptop, with Redis on the same machine,
the page renders in 20 ms. In production, with Redis in another availability zone, it
takes most of a second.

### The cost is the waiting, not the work

Redis runs each of these reads in about a microsecond. What takes time is the **round
trip**: the command travels to the server, the reply travels back, and only then does
redis-py send the next command. With a 2 ms network delay each way, every round trip
costs at least 4 ms, and 200 of them cost 0.8 s, whatever the server does. The evidence
run measured 200 SETs at 2 ms RTT: 0.586 s one at a time, 0.007 s in one batch.

```text
one at a time          pipelined
cmd ->                 cmd cmd cmd ... cmd ->
      <- reply                 <- reply reply ... reply
cmd ->
      <- reply         (one wait, however many commands)
...  200 waits
```

### Pipelines

A **pipeline** queues commands on the client and sends them in one write; Redis runs
them in order and the client reads all the replies at once.

```python
pipe = r.pipeline(transaction=False)
pipe.get("seats:3")
pipe.hgetall("event:3")
seats, event = pipe.execute()       # replies in the order the commands were queued
```

`transaction=False` is a plain batch. With the default (`True`), redis-py wraps the
batch in MULTI/EXEC, so no other client's command runs in the middle; you need that
only when the commands must apply together, and it is not what makes a pipeline fast.
A pipeline is not atomic otherwise: other clients' commands can run between yours.

Batching works when the commands don't depend on each other's replies. When they do (read
an id, then fetch what it points to), batch each step: one round trip per step, not per
item. Multi-key commands such as `MGET seats:1 seats:2 ...` batch reads of one type in
a single command.

## Common traps

- **A pipeline per item.** A pipeline with 5 commands, executed 40 times, is still 40
  round trips.
- **Executing inside the loop.** `pipe.execute()` belongs after the loop.

## Try it

The lab adds 2 ms each way between `main.py` and Redis. Change `render_home` so that the
page's 200 reads take at most 10 round trips and the program finishes within 1 s,
with the same cards.

### What to look for

The starter prints a render time of about a second; yours a few milliseconds. In the
Commands tab, your reads share one batch number.
