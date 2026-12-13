---
title: Pools under load
summary: 200 requests at once against a pool of 100 and a server that accepts 64 clients. Size the pool on purpose and make busy moments wait instead of fail.
kind: code
minutes: 8
stage: failure
concepts: [connection-pools, maxclients, connection-reuse]
assumes: [One client per process]
sources:
- "target/redis-py/redis/connection.py#BlockingConnectionPool"
- "target/redis-py/redis/connection.py#ConnectionPool"
- "target/redis/redis.conf:1133"
- "docs/evidence/client_patterns.py"
runtime: {timeout: 30}
redis:
  topology: standalone
  config: {maxclients: 64}
  seed:
  - {gen: strings, pattern: "event:{i}", value: "gig-{i}", count: 40}
  events:
  # Every command takes at least 30 ms to come back: a busy network between the app and Redis.
  - {op: delay, node: redis, ms: 30, note: "30 ms of network latency on every command"}
checks:
- id: all-ok
  type: report
  title: All 200 requests succeeded
  json: {ok: 200, failed: 0}
  hint: "The program prints the names of the exceptions it saw; each one tells you which limit was hit, the pool's or the server's."
- id: counted
  type: value
  title: "`views:total` counts all 200 requests"
  key: views:total
  equals: 200
- id: budget
  type: connections
  title: The process stays within its budget of 20 connections
  max: 20
  hint: "Three copies of this worker share a server that accepts 64 clients, so each may use 20."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`MaxConnectionsError` comes from redis-py: the pool refused to open a connection past `max_connections` (100 by default). `MaxClientsReachedError` comes from Redis: the server had reached `maxclients`."
- "A `ConnectionPool` raises when it is out of connections; a `BlockingConnectionPool` makes the caller wait for one, up to its `timeout`."
- "Budget the connections first (maxclients split between the processes), then choose a wait long enough for the queue of requests to drain."
---

Under normal traffic the gigtix web worker is fine. On sale night it fails half its requests
with two errors nobody has seen before:

```text
redis.exceptions.MaxConnectionsError: Too many connections
redis.exceptions.MaxClientsReachedError: max number of clients reached
```

Both are about connections, and they come from opposite ends.

### Two limits

A redis-py client doesn't own a connection; it borrows one from its **connection pool**
for each command (or pipeline) and gives it back. A command that takes 30 ms holds its
connection for 30 ms. With 200 requests in flight, 200 connections are wanted at once.

- **The pool's limit**, `max_connections`: a `ConnectionPool` opens connections on demand
  up to this number (100 by default in redis-py 8.2) and raises `MaxConnectionsError`
  past it. It never waits.
- **The server's limit**, `maxclients` in `redis.conf` (10,000 by default, often much less
  in managed services and containers, and capped by the process's file-descriptor limit).
  Past it, Redis accepts the connection only to reply `-ERR max number of clients
  reached` and close it.

```text
3 worker processes   each with a pool of 100
        |
        v  up to 300 connections
      Redis   maxclients 64
```

The server's limit is shared by every process of every service that talks to it, so a
pool size is a budget: `maxclients` divided between all the processes that connect, with
room left for admin tools, replicas and monitoring.

### Waiting instead of failing

A `BlockingConnectionPool` has the same `max_connections`, but when every connection is
busy the caller waits for one to come back, up to `timeout` seconds, and only then raises
`ConnectionError`. Short bursts queue in your process instead of failing:

```python
pool = redis.BlockingConnectionPool.from_url(
    url, max_connections=..., timeout=...)
r = redis.Redis(connection_pool=pool)  # one per process
```

The wait has to be long enough for the queue to drain: requests ahead of you × time per
request ÷ connections. A wait that is too short just moves the failure. The sync and
asyncio clients have the same two pool classes and behave the same
way.

### The task

This run's Redis accepts at most 64 clients, and the lab adds 30 ms of network latency to
every command. `main.py` handles 200 requests at once as asyncio tasks; each reads an event
and increments `views:total`. In production three copies of this worker share the server,
so each may use at most 20 connections.

Change the client so that all 200 requests succeed and the process never opens more than
20 connections.

## Common traps

- **Raising `max_connections` until the errors stop.** One process then fits; three don't,
  and the server's error replaces the pool's.
- **A blocking pool with a short `timeout`.** The requests at the back of the queue still
  fail, now with "No connection available".
- **A client per task or per request.** Each has its own pool, so the budget is gone
  before the first request finishes.

## Try it

Run the starter and read the error counts it prints. Then replace its pool.

### What to look for

The starter fails about two thirds of the requests: 100 with the pool's error, the rest
with the server's. A good run succeeds 200 times through no more than 20 connections; the
waiting costs about 200 requests × 2 commands × 30 ms ÷ 20 connections, roughly 0.6 s.
