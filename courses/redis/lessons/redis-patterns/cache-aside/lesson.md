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

When an event goes on sale, thousands of visitors hit the same ten event pages over and over. Each page queries the database for the event's title, venue, and price—a 50 ms round trip that returns the exact same row every time. Under a spike in traffic, the database spends all its CPU re-answering identical reads and falls over long before your web servers break a sweat.

**Cache-aside** (also called lazy loading) puts Redis beside the database instead of in front of it. Your application owns the lookup path: check Redis first, fall back to the database on a miss, and copy the result into Redis so the next visitor skips the database entirely.

```text
get_event(7)
  GET cache:event:7 ──hit──▶ return it            (~0.2 ms)
        │
        │ miss (nil)
        ▼
  eventdb.fetch_event(7)                          (~50 ms)
  SET cache:event:7 <json> EX 300                 save copy
  return row
```

### Three choices that make or break cache-aside

A naive cache works on the first test and fails quietly in production. Three details separate a resilient cache-aside implementation from a fragile one:

- **Set the TTL atomically with the write.** Every cache entry needs an expiration. The TTL bounds how stale a page can get after a price change, and it evicts cold events nobody visits anymore. Always pass the TTL in the same `SET` command (`SET key value EX 300`). Issuing `SET` followed by `EXPIRE` creates a crash window: if the process dies between the two commands, that key lives forever and serves stale data until someone deletes it manually.
- **Cache negative results ("not found").** Redis returns `None` for a key that has never been cached *and* for a key that does not exist in the database. If you only cache non-empty rows, every request for a bogus ID like event `404` punches straight through to the database—a failure mode known as **cache penetration**. Scrapers and misbehaving clients that walk sequential IDs will turn that into a steady load on your database. Caching the empty result `{}` with a shorter TTL (say, 30 seconds instead of 300) stops repeated misses without hiding an event for long if that ID is later created.
- **Preserve the return contract.** Callers should not be able to tell whether a row came from Redis or the database. Because `eventdb.fetch_event` returns a `dict` of strings (or `{}` when missing), serializing with `json.dumps` on write and `json.loads` on read round-trips both existing rows and `{}` unchanged.

In `redis-py`, the lookup and atomic write look like this:

```python
cached = r.get("cache:event:7")                  # str, or None on a miss
r.set("cache:event:7", json.dumps(row), ex=300)  # SET ... EX 300 in one step
```

> [!NOTE]
> In this lab, `eventdb.py` simulates the slow database by storing rows in Redis under `db:event:<id>` and sleeping on each read. Every database query appears in the Commands tab as `HGETALL` from the client named `eventdb`, so you can count exactly how many reads bypassed your cache.

## Common traps

- **Skipping the TTL.** Without an expiration, an event stays pinned at its initial price forever, even after the database updates.
- **Calling `SET` and `EXPIRE` separately.** Two commands mean two round trips and a failure window between them where a crashed worker leaves behind a permanent key.
- **Checking `if row:` before caching.** Treating an empty `{}` as "nothing to cache" looks tidy, but it lets every request for event `404` bypass Redis and hit the database.

## Try it

In `main.py`, five visitors browse events `1` through `10` and a bot requests missing event `404` on each pass, followed by two final lookups (`event_7` and `event_404`)—57 calls to `get_event` in total. Right now, `get_event` calls `eventdb.fetch_event(event_id)` directly on every request.

Run the starter first to see all 57 queries hit `eventdb`. Then update `get_event` so that it:

1. Checks `cache:event:<id>` first and returns the parsed `dict` on a hit.
2. On a miss, calls `eventdb.fetch_event(event_id)` and stores the JSON-serialized result in `cache:event:<id>` with a TTL in the same `SET` command.
3. Caches missing events (`{}`) as well, so event `404` only hits the database once.
4. Returns the exact same `dict` shape on hits and misses.

### What to look for

Filter the Commands tab on client `eventdb`. With the starter, you will see 57 `HGETALL` queries; with cache-aside working, that drops to 11 (one per distinct event, including `404`). In the Keys tab, you will see 11 `cache:event:*` keys sitting beside `db:event:*`, each with a TTL counting down—and no separate `EXPIRE` commands in the log.
