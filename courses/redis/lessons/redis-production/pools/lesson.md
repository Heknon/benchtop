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

Under steady traffic, gigtix's async web workers look healthy. The minute a tour goes on
sale, 200 requests hit Redis concurrently and two-thirds of them fail with two different
connection errors:

```text
redis.exceptions.MaxConnectionsError: Too many connections
redis.exceptions.MaxClientsReachedError: max number of clients reached
```

Both errors mean "no connection available," but they come from opposite ends of the wire.

## Two limits: the pool and the server

A `redis-py` client does not hold one socket open per request; it borrows a connection
from its **connection pool** for each command (or pipeline) and returns it when the reply
arrives. When each command takes 30 ms over a busy network, 200 concurrent tasks try to
hold 200 sockets simultaneously — colliding with two ceilings:

- **Client-side (`max_connections`):** the default `ConnectionPool` opens sockets on
  demand up to `max_connections` (100 by default in `redis-py` 8.2). The 101st concurrent
  caller immediately raises `MaxConnectionsError` — it never waits.
- **Server-side (`maxclients`):** `redis.conf` caps total simultaneous clients across
  every process talking to Redis (10,000 by default, often much lower in containers or
  managed tiers, and bounded by `ulimit -n`). Past `maxclients`, Redis accepts the TCP
  connection only to reply `-ERR max number of clients reached` and close it.

```text
3 worker processes x pool(100) = up to 300 connections
                  │
                  ▼
     Redis (maxclients = 64) ──► -ERR max number of clients

With BlockingConnectionPool(max_connections=20, timeout=5):
3 workers x 20 = 60 <= 64 (4 slots left for admin/monitoring)
200 tasks ──► [queue in worker] ──► 20 connections ──► Redis
```

Sizing a pool is therefore a **budgeting exercise**: divide `maxclients` across every
worker process and service sharing that Redis, leaving headroom for replicas, monitoring,
and admin CLI sessions.

## Queuing bursts with `BlockingConnectionPool`

Once a worker's pool is capped to its budget (say, 20 connections), a burst of 200
concurrent requests needs to **wait** briefly for a socket to come back instead of
failing immediately. `BlockingConnectionPool` enforces the same `max_connections` cap,
but queues callers up to `timeout` seconds before raising `ConnectionError`:

```python
pool = redis.BlockingConnectionPool.from_url(
    url, max_connections=20, timeout=5, decode_responses=True
)
r = redis.Redis(connection_pool=pool)
```

Both `redis` (sync) and `redis.asyncio` provide `BlockingConnectionPool` with the same
interface. Size `timeout` so the queue has time to drain:

`queue drain time ≈ (requests × commands_per_request × latency) / max_connections`

Here, 200 requests × 2 commands (`GET` + `INCR`) × 30 ms ÷ 20 connections is ~0.6 seconds,
so a multi-second `timeout` (such as 5 seconds) absorbs the burst comfortably.

> [!TIP]
> Remember to clean up both the client (`await r.aclose()`) and the pool
> (`await pool.disconnect()`) when an async process shuts down.

## Common traps

- **Raising `max_connections` to silence `MaxConnectionsError`.** That pushes the failure
  onto Redis (`MaxClientsReachedError`) and starves sibling worker processes.
- **Setting `timeout` too low on `BlockingConnectionPool`.** Tasks at the back of the
  queue still time out waiting for a slot, raising `ConnectionError: No connection
  available`.
- **Creating a new `Redis` client per request or task.** Each client allocates its own
  pool, bypassing your per-process connection budget immediately.

## Try it

This lab's Redis runs with `maxclients 64` and 30 ms of network latency on every command.
`main.py` launches 200 concurrent `asyncio` tasks (`handle`), each calling `GET` on an
`event:*` key and `INCR` on `views:total`. Three copies of this worker share the server in
production, giving this process a budget of **at most 20 connections**.

1. Run the starter and inspect the `errors:` summary to see both `MaxConnectionsError`
   and `MaxClientsReachedError`.
2. Replace `redis.Redis.from_url(...)` in `main()` with a `BlockingConnectionPool.from_url`
   capped at `max_connections=20` and a `timeout` long enough to drain the 200-request
   burst, then pass `connection_pool=pool` to `redis.Redis(...)`.

### What to look for

The starter fails roughly two-thirds of the 200 requests. Your updated program should
print `errors: none` and `{"ok": 200, "failed": 0}`, leave `views:total` at `200`, and
never open more than 20 connections to Redis.

