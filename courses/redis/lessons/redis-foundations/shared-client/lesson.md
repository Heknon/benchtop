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

Calling `redis.Redis.from_url(...)` inside a web request handler looks clean and works
fine on your laptop. Under real traffic, it wrecks Redis. Opening a TCP connection
costs far more than the `GET` or `INCR` you send over it: every new connection has to
complete a TCP handshake, `HELLO`, `AUTH`, and `CLIENT SETINFO` before running your
first command, and it stays open until Python's garbage collector eventually closes it.

Serve 50 requests that each create a client and you open 50 connections; serve 10,000
under load and Redis hits `maxclients` (10,000 by default) and starts refusing
connections for *every* service sharing that server.

### What a `redis-py` client actually is

A `redis.Redis` instance is not a single TCP socket. It owns a **connection pool**
(`ConnectionPool`): whenever a thread executes a command, the pool lends it an idle
connection (opening a new one only if none is free) and takes it back as soon as the
reply arrives.

```text
  client per request:   50 requests -> 50 pools -> 50 sockets

  one shared client:    50 requests (4 workers)
                            |
                            v
                      [ 1 ConnectionPool ] -> <= 4 sockets
```

Because `ConnectionPool` is **thread-safe**, one client per process is all you need for
synchronous frameworks like Flask or Django. Four worker threads running commands at
the same time open at most four connections and reuse them for thousands of requests:

```python
# Created once at process startup (or module level)
r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

def handle_request(request_id: int) -> str | None:
    return r.hget(f"event:{request_id}", "name")
```

### Sharing the `asyncio` client

`redis.asyncio.Redis` exposes the same API with `await` and manages its own async
connection pool. The one extra rule: its pool binds to the **event loop** it runs on.
Create the async client once inside the running loop (for example, in a FastAPI
lifespan hook or at the start of your async entrypoint), share it across all
coroutines, and close it cleanly at shutdown with `await client.aclose()`:

```python
async def serve_async():
    ar = aioredis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    try:
        ...  # share `ar` across concurrent coroutines
    finally:
        await ar.aclose()
```

Just like threads, the number of open connections scales with how many commands are in
flight at the exact same instant, not the total number of requests served.

## Common traps

- **Creating a client inside the request handler.** Every request allocates a brand-new
  pool and opens a brand-new TCP connection, leaking sockets until GC runs.
- **Creating an `asyncio` client at module import time.** If you instantiate
  `redis.asyncio.Redis` before `asyncio.run(...)` creates the event loop, commands can
  fail with `"attached to a different loop"` errors.

## Try it

`main.py` serves 50 requests through a 4-worker `ThreadPoolExecutor` (`handle_request`)
and 50 requests through `asyncio` with a concurrency limit of 4
(`handle_request_async`). Right now, both handlers create a new client on every call.

Refactor `main.py` so the threaded handler shares one sync client and the async handler
shares one `asyncio` client (created inside `serve_async` and closed when done). All
100 requests must still increment `page:views` and fetch their event names, using at most
10 connections in total.

### What to look for

The starter opens roughly 100 connections. Your fixed version should open only a
handful — roughly one per concurrent worker — while still reporting
`{"served": 100, "missing": 0}` and `page:views == 100`.

