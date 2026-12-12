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

A page reads `event:7:title` from Redis on every view. Each read is a round trip, about
0.2 ms on this lab and far more across a data centre, for a value that changes a few times a
year. Caching it in the process (a dict) saves the round trip, but then nobody tells the
process when the title does change.

**Client-side caching** keeps a copy in the client's memory *and* has the server tell the
client when a key it copied changes. Redis does this with **tracking**: a connection that
has run `CLIENT TRACKING ON` is remembered for every key it reads, and when any client
modifies one of those keys, Redis sends an **invalidation** message to the reader, which
drops its copy. The next read goes to Redis again.

```text
reader                       Redis                     box office
GET event:7:title  ───────▶  remembers: reader
                   ◀───────  "Velvet Static"           (cached in reader)
GET (from memory, no trip)
                             ◀───────  SET event:7:title "...Hall 2"
invalidate event:7:title ◀──
GET event:7:title  ───────▶  "...Hall 2"               (cached again)
```

In redis-py the client manages all of it. It needs RESP3, the protocol in which Redis can
push messages on a normal connection (`protocol=3`):

```python
from redis.cache import CacheConfig
r = redis.Redis.from_url(url, protocol=3, cache_config=CacheConfig())
```

On this lab, 100 GETs of one key with that client reached the server once
(`docs/evidence/client_patterns.out`).

### The options

| `CacheConfig(...)` | Default | What it controls |
|---|---|---|
| `max_size` | 10,000 | entries kept in the process; beyond it, `eviction_policy` (LRU by default) drops some |
| `tracking_mode` | `TrackingMode.PLAIN` | `PLAIN`: Redis tracks every read and the client caches every cacheable reply. `OPTIN`: only reads preceded by `CLIENT CACHING YES` are tracked. `OPTOUT`: all but reads preceded by `CLIENT CACHING NO` |
| `cache_predicate` | none | `(command, keys) -> bool`, consulted in `OPTIN` and `OPTOUT` modes: which reads to cache. redis-py sends the `CLIENT CACHING` line for you |

Caching every key isn't free. Redis keeps a table of which client read which key (up to
`tracking-table-max-keys`), and every write to a tracked key sends an invalidation. A key
that changes as often as it is read gains nothing: the copy is gone before it is used, and
each change costs a message. Such keys are better read from Redis every time.

### The task

The page shows a title that rarely changes and a seat count that changes every 5 ms
(another service sells seats). Halfway through, the box office renames the event. Configure
the `reader` client so that:

- the title is served from the client's memory (at most 5 GETs reach Redis for 400 views),
- the page shows the new title after the rename,
- every seat-count read still goes to Redis (400 GETs).

Keep the client name `reader`: the checks look for it.

## Common traps

- **A dict in the process.** Fast, and stale for ever after the rename.
- **Caching everything.** With the plain mode, the seat count is cached too: reads may be
  served from a copy while a sale's invalidation is still on its way, and Redis sends the
  reader a message for every sale.

## Try it

Run the starter and count the `reader` GETs. Add `protocol=3` and a `CacheConfig()`, run
again, then pick what to cache.

### What to look for

With caching on, the title's GETs drop to a handful; the Commands tab shows `CLIENT TRACKING`
in the reader's handshake. With an opt-in predicate, each title read that does reach Redis is
preceded by `CLIENT CACHING YES`, and the seat-count GETs stay at one per view.
