---
title: Client-side caching
summary: Keep hot keys in your process's memory and let Redis tell the client when they change. Choose what to cache, because not every key is worth it.
kind: code
minutes: 8
stage: options
concepts: [client-side-caching]
assumes: [Cache-aside]
sources:
- "target/redis-py/redis/cache.py#CacheConfig"
- "target/redis-py/redis/cache.py#TrackingMode"
- "target/redis/src/tracking.c#enableTracking"
- "docs/evidence/client_patterns.py"
runtime: {timeout: 30, env: {MALLOC_ARENA_MAX: "2"}}  # threads within the memory limit
redis:
  topology: standalone
  seed:
  - [SET, "event:7:title", "Velvet Static"]
  - [SET, "event:7:seats_left", "5000"]
checks:
- id: titles
  type: commands
  title: The title was fetched from Redis at most 5 times for 400 page views
  cmd: GET
  args: ["event:7:title"]
  client: reader
  count: {min: 1, max: 5}
  hint: "Every `GET event:7:title` from client `reader` in the Commands tab is a read the client could have answered from memory."
- id: fresh
  type: report
  title: After the box office renamed the event, the page shows the new title
  json: {title_after_update: "Velvet Static (moved to Hall 2)"}
  hint: "A dictionary in your process doesn't know the key changed in Redis. Something has to tell it."
- id: tracking
  type: commands
  title: The reader asked Redis to track the keys it caches
  cmd: "CLIENT|TRACKING"
  client: reader
  count: {min: 1}
- id: seats
  type: commands
  title: Every seat-count read reached the server (400 of 400)
  cmd: GET
  args: ["event:7:seats_left"]
  client: reader
  count: 400
  hint: "Seats sell every 5 ms. A cached seat count is invalidated about as often as it is read, and each sale costs Redis an invalidation message to the reader. Cache the titles only."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "redis-py's client-side cache needs RESP3: `protocol=3` and `cache_config=CacheConfig()` on the client."
- "`CacheConfig(tracking_mode=TrackingMode.OPTIN, cache_predicate=...)` caches only the reads your predicate accepts. The predicate gets the command name and its keys."
- "`from redis.cache import CacheConfig, TrackingMode`; a predicate like `lambda cmd, keys: all(k.endswith(':title') for k in keys)`."
---

Even when a value already lives in Redis, every `GET` still pays a network round trip and consumes Redis CPU. For a hot, rarely changing key like `event:7:title`, sending thousands of identical `GET` requests per second across the network wastes bandwidth and turns Redis into a bottleneck. Storing the title in a plain Python `dict` inside your app server eliminates the round trip—until the box office renames the event and your server keeps showing the old title until the next restart.

**Client-side caching** combines local-memory speed with server-driven invalidation. When a client connects over **RESP3** and enables tracking (`CLIENT TRACKING ON`), Redis records which keys that client has read in a server-side tracking table. The moment *any* client modifies a tracked key, Redis pushes an **invalidation** message down the same connection; the client evicts its local copy, and the next read fetches the fresh value from Redis.

```text
reader (RESP3)           Redis              box office
GET event:7:title ─────▶ tracks reader
  (stored in RAM) ◀───── "Velvet Static"
GET (local hit, 0 RTT)
                         ◀───────────────── SET event:7:title
push: invalidate key ◀──
  (drops local copy)
GET event:7:title ─────▶ "...Hall 2"
  (cached again)
```

In `redis-py`, the client handles the local cache, the `CLIENT TRACKING` handshake, and incoming invalidation pushes automatically when you pass `protocol=3` and a `CacheConfig`:

```python
from redis.cache import CacheConfig, TrackingMode

r = redis.Redis.from_url(
    URL,
    decode_responses=True,
    protocol=3,
    cache_config=CacheConfig(
        tracking_mode=TrackingMode.OPTIN,
        cache_predicate=lambda cmd, keys: ...,
    ),
)
```

### Choosing what to cache (and what to skip)

Tracking is not free. Redis holds a tracking entry for every key a client caches (bounded by `tracking-table-max-keys`), and every write to a tracked key triggers an invalidation message to every client watching it.

That makes **read-heavy, rarely modified keys** (like event titles, feature flags, or config) ideal for client-side caching, while **write-heavy keys** (like a live `seats_left` counter decremented every 5 ms) are actively harmful to cache: the local copy is invalidated almost immediately, Redis burns CPU pushing invalidations on every sale, and your app can still read a stale count while an invalidation is in flight.

`CacheConfig` lets you control both memory bounds and selectivity:

| Option | Default | What it controls |
|---|---|---|
| `max_size` | `10_000` | Maximum entries kept in local memory before `eviction_policy` (LRU by default) evicts old entries |
| `tracking_mode` | `TrackingMode.PLAIN` | `PLAIN` tracks every cacheable read; `OPTIN` tracks only reads preceded by `CLIENT CACHING YES`; `OPTOUT` tracks everything except reads preceded by `CLIENT CACHING NO` |
| `cache_predicate` | `None` | Callback `(command, keys) -> bool` consulted in `OPTIN`/`OPTOUT` modes; `redis-py` sends `CLIENT CACHING` automatically when the predicate matches |

> [!NOTE]
> RESP3 (`protocol=3`) is required for single-connection client-side caching because RESP2 cannot multiplex server-pushed invalidation frames onto a normal request/response connection.

## Common traps

- **Caching in a plain Python dict.** Fast, but there is no server invalidation path—once the box office renames the event, your process serves the old title indefinitely.
- **Using `TrackingMode.PLAIN` for mixed workloads.** Caching `event:7:seats_left` alongside `event:7:title` causes constant invalidation churn on every seat sale and reduces the live seat counter's freshness.
- **Forgetting `client_name="reader"` when reconfiguring the client.** Keep `client_name="reader"` on the client constructor so the Commands tab and checks can identify your reader's traffic.

## Try it

In `main.py`, a background thread simulates another service selling a seat every 5 ms (`DECR event:7:seats_left`), while the main loop renders 400 page views—reading both `event:7:title` and `event:7:seats_left` on each view. Halfway through (at view 200), the box office renames `event:7:title` to `"Velvet Static (moved to Hall 2)"`. Right now, `reader` has no client-side cache, so all 800 `GET`s hit Redis.

Run the starter first and inspect the Commands tab. Then update the `reader` client configuration (leaving the traffic harness below it untouched) so that:

1. `reader` uses RESP3 (`protocol=3`) and `CacheConfig` with `TrackingMode.OPTIN` (or `OPTOUT`) and a `cache_predicate` that caches only `:title` keys.
2. `event:7:title` is served from local memory (at most 5 `GET`s reach Redis across 400 page views) and picks up the new title after the rename.
3. Every `event:7:seats_left` read still goes straight to Redis (all 400 `GET`s).

### What to look for

Filter the Commands tab on client `reader`. After enabling selective client-side caching, you will see `CLIENT TRACKING` during connection setup, `CLIENT CACHING YES` immediately before the handful of `GET event:7:title` calls (once initially, and again after the invalidation from the rename), and all 400 `GET event:7:seats_left` calls hitting Redis cleanly without tracking overhead.
