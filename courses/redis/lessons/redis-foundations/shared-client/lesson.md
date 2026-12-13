---
title: One client per process
summary: Create one redis-py client when the process starts and share it between requests, threads and coroutines, instead of one per request.
kind: code
minutes: 6
stage: happy
concepts: [connection-reuse, async-client]
assumes: [Your first keys]
sources:
- "target/redis-py/redis/connection.py#ConnectionPool"
- "target/redis-py/redis/asyncio/client.py#Redis"
- "docs/evidence/basics.py"
runtime: {timeout: 30}
redis:
  topology: standalone
  seed:
  - [HSET, "event:0", name, Blue Note Trio]
  - [HSET, "event:1", name, Fado Night]
  - [HSET, "event:2", name, Late Jazz Session]
  - [HSET, "event:3", name, Swing Orchestra]
  - [HSET, "event:4", name, Piano Bar]
checks:
- id: connections
  type: connections
  title: 100 requests used at most 10 connections
  max: 10
  hint: Each new client brings its own connection pool, and each pool opens its own connections.
- id: views
  type: value
  title: "Every request was counted: `page:views` is 100"
  key: "page:views"
  equals: 100
- id: report
  type: report
  title: Every request found its event
  json: {served: 100, missing: 0}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Open the Connections count in the Commands tab: how many does the starter open, and how many requests are there?"
- "Move the client out of the handler: create it once, at module level or at application startup, and use it from every request."
- "The asyncio client is created inside the running event loop (for example at the start of `serve_async`) and closed with `await client.aclose()`."
---

Opening a TCP connection to Redis costs more than most commands sent over it: a
handshake, `AUTH`, `HELLO`, `CLIENT SETINFO`, then the command. Code that builds a new
client for every request pays that on every request, and leaves each connection open
until the garbage collector gets to it. In the evidence run, 50 requests that each made a
client opened 50 connections; with one shared client they opened 1.

Under load it gets worse: `connected_clients` climbs into the thousands, the server
spends its time accepting connections, and eventually hits `maxclients` (10,000 by
default) and refuses new ones, for every service that shares it.

### What a client is

`redis.Redis(...)` (or `Redis.from_url(...)`) does not connect by itself. It owns a
**connection pool** (`ConnectionPool` in `connection.py`): each command takes an idle
connection from the pool, or opens one if none is idle, and returns it afterwards. So:

- one client per process is enough, and it is **thread-safe**: four threads running
  commands at once use up to four connections, then reuse them;
- a client per request means a pool per request, and a connection per request.

```python
r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)  # at startup

def handle_request(request_id):
    return r.hget(f"event:{request_id}", "name")                         # per request
```

### The asyncio client

`redis.asyncio.Redis` has the same API with `await`. Its pool belongs to the event loop
it first runs on, so create it inside the loop (at application startup, for example a
FastAPI lifespan handler), share it between coroutines, and close it at shutdown with
`await r.aclose()`. Concurrent coroutines each borrow a connection, so the number of
connections follows how many commands are in flight at once.

## Common traps

- **A client inside the handler.** Every request opens a connection and nothing closes
  it.
- **An asyncio client created at import time** and used from another event loop: it
  fails with "attached to a different loop" errors.

## Try it

`main.py` serves 50 requests through a thread pool and 50 through asyncio, four at a time
in each. Make both handlers use one shared client each (one sync, one asyncio), so that
the 100 requests use at most 10 connections, and every request is still counted and
answered.

### What to look for

The starter opens about 100 connections. Yours opens a handful: about one per request in
flight at the same time.
