---
title: Cache-aside
summary: Put Redis in front of a slow database. Read from the cache, fall back to the database on a miss, and store what you read with a TTL.
kind: code
minutes: 8
stage: happy
concepts: [cache-aside]
assumes: [Keys that expire]
sources:
- "target/redis/src/t_string.c#setGenericCommand"
- "docs/evidence/basics.py"
runtime: {timeout: 30}
redis:
  topology: standalone
  seed:
  - [HSET, "db:event:1", title, "Night Shift", venue, "Hall 1", price, "40"]
  - [HSET, "db:event:2", title, "Brass Tacks", venue, "Arena", price, "55"]
  - [HSET, "db:event:3", title, "Low Tide", venue, "Hall 2", price, "30"]
  - [HSET, "db:event:4", title, "The Quiet Hours", venue, "Hall 1", price, "35"]
  - [HSET, "db:event:5", title, "Paper Moons", venue, "Arena", price, "60"]
  - [HSET, "db:event:6", title, "Second Wind", venue, "Hall 2", price, "25"]
  - [HSET, "db:event:7", title, "Velvet Static", venue, "Hall 1", price, "45"]
  - [HSET, "db:event:8", title, "North Star Choir", venue, "Arena", price, "20"]
  - [HSET, "db:event:9", title, "Glass Harbour", venue, "Hall 2", price, "50"]
  - [HSET, "db:event:10", title, "Late Bloomers", venue, "Hall 1", price, "30"]
checks:
- id: db-calls
  type: commands
  title: The database was asked once per event, 11 queries for 57 page reads
  cmd: HGETALL
  client: eventdb
  count: 11
  hint: "Each `HGETALL db:event:<id>` from client `eventdb` is one database query. Count how many of yours hit the same id. Event 404 doesn't exist: what happens on the second request for it?"
- id: cached
  type: keys
  title: "11 `cache:event:*` keys, each with a TTL"
  pattern: "cache:event:*"
  count: 11
  ttl: {min: 1, max: 86400}
  hint: "One key per event read, event 404 included. A cache entry without a TTL is served for ever, however much the database changes."
- id: one-command
  type: commands
  title: Each value got its TTL in the same command that stored it
  cmd: [EXPIRE, PEXPIRE, EXPIREAT, PEXPIREAT]
  args: ["~^cache:"]
  count: {max: 0}
  hint: "If the process dies between SET and EXPIRE, the key never expires. `SET` takes the TTL itself."
- id: results
  type: report
  title: The pages show what the database holds
  json:
    event_7: {title: "Velvet Static", venue: "Hall 1", price: "45"}
  hint: "Return the same dict `eventdb.fetch_event` returns, whether it came from the cache or the database: JSON round-trips a dict of strings unchanged."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Open the Commands tab and filter on client `eventdb`: every row there is a query your cache didn't absorb."
- "`r.get(key)` returns None on a miss. Serialise the row with `json.dumps` and store it with `r.set(key, value, ex=seconds)`."
- "The database returns `{}` for event 404. If you only cache rows that exist, every request for a missing event reaches the database."
---

The event pages of a ticketing site read each event from a database. A query takes about
50 ms, and the same ten events are read again and again. Without a cache, the database does
the same work for every page view, and it is the first thing to fall over when traffic
grows.

**Cache-aside** (also called lazy loading) keeps a copy of what was read in Redis, next to
the database rather than in front of it. The application, not Redis, decides what goes into
the cache:

```text
get_event(7)
  GET cache:event:7 ──hit──▶ return it              (~0.2 ms)
        │ miss (nil)
        ▼
  query the database                                 (~50 ms)
  SET cache:event:7 <row> EX 300                     store for next time
  return it
```

Three decisions make or break it:

- **The TTL.** Every cache entry gets one. It is the upper bound on how stale a page can
  be, and it is what cleans up entries nobody reads any more. Set it in the same command
  that writes the value: `SET key value EX 300` is one atomic step, while `SET` followed by
  `EXPIRE` leaves a key that lives for ever if the process dies in between.
- **What a miss means.** `GET` returns nil both for "not cached yet" and "never existed".
  If the database says there is no such row, cache that answer too (an empty value, with a
  shorter TTL), or every request for a missing id goes to the database. Bots that walk ids
  find this fast.
- **The format.** The cached copy must give the caller exactly what the database would.
  A row of strings survives `json.dumps` and `json.loads` unchanged; a Redis hash per entry
  works too.

In redis-py:

```python
cached = r.get("cache:event:7")                          # str, or None on a miss
r.set("cache:event:7", json.dumps(row), ex=300)          # SET ... EX 300
```

### The lab

`eventdb.py` is the database: `eventdb.fetch_event(id)` returns a row as a dict, or `{}`
if the event doesn't exist. Its rows sit in this run's Redis under `db:event:<id>` so the
checker can read them, and every query shows in the Commands tab as `HGETALL` from the
client named `eventdb`. Your code only calls `fetch_event`.

### The task

`main.py` renders the pages: five visitors read events 1 to 10, and a bot asks for event
404 each time. Write `get_event` so that:

- it reads `cache:event:<id>` first and only queries the database on a miss,
- it stores what the database returned, with a TTL in the same `SET`,
- a missing event is cached too, so event 404 is queried once,
- it returns the same dict the database would.

## Common traps

- **No TTL.** The page is cached for ever; a price change never shows.
- **`SET` then `EXPIRE`.** Two commands, two chances; the second one doesn't always run.
- **Not caching "not found".** Correct, but the database still answers every request for
  an id that doesn't exist.

## Try it

Run the starter first and count the `eventdb` rows in the Commands tab. Then add the cache
and run again.

### What to look for

The `eventdb` queries drop from one per page read to one per distinct event. The Keys tab
shows the `cache:event:*` entries, each with a TTL counting down, next to the `db:event:*`
rows they were copied from.
