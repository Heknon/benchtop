---
title: The stampede at expiry
summary: When a popular page expires, every reader misses at once and queries the database. Rebuild each page once, and keep pages from expiring together.
kind: code
minutes: 10
stage: failure
concepts: [cache-stampede]
assumes: [Cache-aside]
sources:
- "docs/evidence/client_patterns.py"
- "target/redis/src/t_string.c#setGenericCommand"
- "target/redis/src/expire.c#activeExpireCycle"
runtime: {timeout: 40, env: {MALLOC_ARENA_MAX: "2"}}  # 200 threads within the memory limit
redis:
  topology: standalone
  seed:
  - [HSET, "db:event:1", title, "Event 1", venue, "Hall 2", price, "25"]
  - [HSET, "db:event:2", title, "Event 2", venue, "Hall 3", price, "30"]
  - [HSET, "db:event:3", title, "Event 3", venue, "Hall 1", price, "35"]
  - [HSET, "db:event:4", title, "Event 4", venue, "Hall 2", price, "40"]
  - [HSET, "db:event:5", title, "Event 5", venue, "Hall 3", price, "45"]
  - [HSET, "db:event:6", title, "Event 6", venue, "Hall 1", price, "50"]
  - [HSET, "db:event:7", title, "Event 7", venue, "Hall 2", price, "55"]
  - [HSET, "db:event:8", title, "Event 8", venue, "Hall 3", price, "60"]
  - [HSET, "db:event:9", title, "Event 9", venue, "Hall 1", price, "65"]
  - [HSET, "db:event:10", title, "Event 10", venue, "Hall 2", price, "70"]
  - [HSET, "db:event:11", title, "Event 11", venue, "Hall 3", price, "75"]
  - [HSET, "db:event:12", title, "Event 12", venue, "Hall 1", price, "80"]
  - [HSET, "db:event:13", title, "Event 13", venue, "Hall 2", price, "85"]
  - [HSET, "db:event:14", title, "Event 14", venue, "Hall 3", price, "90"]
  - [HSET, "db:event:15", title, "Event 15", venue, "Hall 1", price, "95"]
  - [HSET, "db:event:16", title, "Event 16", venue, "Hall 2", price, "100"]
  - [HSET, "db:event:17", title, "Event 17", venue, "Hall 3", price, "105"]
  - [HSET, "db:event:18", title, "Event 18", venue, "Hall 1", price, "110"]
  - [HSET, "db:event:19", title, "Event 19", venue, "Hall 2", price, "115"]
  - [HSET, "db:event:20", title, "Event 20", venue, "Hall 3", price, "120"]
checks:
- id: db-calls
  type: commands
  title: The database answered about one query per expired page (at most 50 in all)
  cmd: HGETALL
  client: eventdb
  count: {min: 20, max: 50}
  hint: "Filter the Commands tab on client `eventdb`: after the warm-up, how many queries for `db:event:7` arrive within the same 100 ms? Every reader that missed ran its own."
- id: readers
  type: report
  title: All 200 readers got their page, with no errors
  json: {readers: 200, errors: 0, wrong: 0}
  hint: "A reader that waits for someone else's rebuild must still return the page, and must not wait for ever if the rebuild never comes."
- id: spread
  type: report
  title: Pages cached together expire at least 1 s apart
  json: {ttl_spread_ms: {min: 1000}}
  hint: "The warm-up caches all 20 pages within a few milliseconds. With the same TTL they all expire within the same few milliseconds too."
- id: leftovers
  type: keys
  title: Every key your program left behind expires (no lock without a TTL)
  pattern: "[^d]*"
  no_ttl: false
  hint: "A rebuild lock without a TTL outlives a reader that crashes while holding it, and then nobody rebuilds that page again."
- id: lock-ttl
  type: commands
  title: Every lock taken with SET NX carried its own TTL
  cmd: SET
  args: "^(?!.*\\b(?i:PX|EX|PXAT|EXAT)\\b).*\\b(?i:NX)\\b"
  count: {max: 0}
  fail: "Your program took a lock with SET NX and no TTL."
  hint: "If the reader holding it crashes before its DEL, the lock stays for ever and nobody rebuilds that page again. Give the SET a PX."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Compare the starter's `eventdb` rows with the number of distinct pages: 20 pages, around 200 queries."
- "`r.set(f'rebuild:{key}', '1', nx=True, px=2000)` returns True for exactly one reader. The others sleep briefly and read the cache again. Once you hold the lock, read the cache once more: the previous holder may have filled it and let go between your GET and your SET."
- "For the spread, give each page a TTL of a few seconds plus a random extra: `px=int((3 + random.uniform(0, 2)) * 1000)`."
---

A hot event page gets 200 requests per second and sits in Redis with a short TTL. While the key is alive, the database is completely idle. Then the TTL hits zero. The very next request misses and starts a 100 ms database query. Before that query finishes, 19 more requests for the same page arrive, miss the same empty key, and launch 19 more identical queries. That sudden pile-up is a **cache stampede** (or dogpiling): the cache fails at the exact moment traffic is heaviest.

Worse still, caches are often populated in a batch—after a deploy, a Redis restart, or a warm-up script. When 20 pages are written at the same millisecond with the same 3-second TTL, all 20 keys vanish at the exact same millisecond three seconds later, sending every page's stampede to the database together:

```text
t=0.000  warm-up: SET cache:event:1..20 EX 3     all at once
t=3.000  all 20 keys expire in the same millisecond
t=3.001  200 readers: GET -> nil -> 200 DB queries
t=3.101  200 SETs of the exact same 20 rows
```

### Two problems, two fixes

Stopping a stampede completely requires solving both the per-key pile-up and the synchronized expiry:

1. **Single-flight rebuilds (per-key lock with double-checking).** When a reader misses, it tries to claim a short-lived rebuild lock using `SET rebuild:<key> 1 NX PX 2000`. Exactly one reader wins the lock, queries the database, populates the cache, and deletes the lock. Every other reader gets `None` from `SET NX`, sleeps briefly (for example, 20 ms), and loops back to `GET` the cache key.

   One subtle race remains: Reader A might finish rebuilding the page and release the lock in the tiny window *after* Reader B's `GET` returned `None` and *before* Reader B calls `SET NX`. Reader B then wins the lock on an already-fresh cache. The fix is **double-checked locking**—after acquiring the lock, run `GET` one more time before hitting the database:

```text
Reader A                          Reader B (1 ms later)
GET cache:event:7 -> nil          GET cache:event:7 -> nil
SET rebuild:.. 1 NX PX 2000 -> OK
GET cache:event:7 -> nil (recheck)
fetch_event(7) ... (100 ms)       SET rebuild:.. NX -> None
                                  sleep 20 ms, retry GET
SET cache:event:7 <row> PX <jit>  ...
DEL rebuild:..                    GET cache:event:7 -> hit!
```

   In `redis-py`, the lock acquisition and bounded wait loop look like this:

```python
if r.set(f"rebuild:{key}", "1", nx=True, px=2000):
    try:
        cached = r.get(key)  # recheck after winning the lock
        if cached is not None:
            return json.loads(cached)
        ...  # query DB, SET cache key with jittered TTL
    finally:
        r.delete(f"rebuild:{key}")
```

   Always put a TTL (`px=2000`) on the rebuild lock so a crashed worker never wedges the key, and bound the waiter loop (for example, 100 retries × 20 ms ≈ 2 s) so a reader falls back to the database rather than hanging forever if a rebuild stalls.

2. **TTL jitter (spread expirations over a window).** Adding a random offset to each key's TTL (`CACHE_TTL + random.uniform(0, 2)`) spreads synchronized writes across a 2-second window. Jitter and locks solve different halves of the problem: jitter prevents 20 keys from expiring in the same millisecond, while the lock prevents 10 readers of one expired key from all hitting the database at once.

> [!TIP]
> For ultra-hot keys where even a 100 ms wait is too slow, teams often store a soft logical expiry inside the cached payload and let one background worker refresh the key early while continuing to serve the slightly stale value—still using a `SET NX` lock so only one worker refreshes at a time.

## Common traps

- **Taking a rebuild lock with `SET NX` and no TTL.** If the rebuilder crashes before `DEL`, the lock stays forever and waiters spin until they time out.
- **Spinning without a retry cap.** Waiters must have a maximum wait time and fall back to the database if the cache never fills.
- **Skipping the second `GET` after acquiring the lock.** Under 200 concurrent readers, a second reader frequently acquires the lock right after the first finishes and releases it; without rechecking the cache, it runs a pointless duplicate query.
- **Using jitter without a lock.** Spreading 20 keys across 2 seconds still lets all 10 concurrent readers of each individual key stampede the database when that key expires.

## Try it

`main.py` warms 20 pages (`db:event:1` through `db:event:20`) in parallel, prints the spread of their TTLs, waits for all 20 keys to expire, and then releases 200 concurrent readers (10 per page) behind a `threading.Barrier`. Each `eventdb.fetch_event` call takes 100 ms. Right now, `get_event` does plain cache-aside with a fixed `CACHE_TTL = 3`, so all 20 keys expire together and all 200 readers stampede the database.

Run the starter first to see the burst, then update `get_event` (leaving the traffic harness below it untouched) so that:

1. Only one reader per expired key queries the database while the other readers wait and read the rebuilt value (at most 50 total `eventdb` queries across warm-up and burst).
2. Every reader returns the right event with zero errors, and waiters have a bounded retry loop.
3. Every `SET ... NX` lock includes a TTL (`px=...`), and the lock is released in a `finally` block.
4. Cached pages get jittered TTLs spread at least 1,000 ms apart—keep them between 3 s and 5 s (`px=int((3 + random.uniform(0, 2)) * 1000)`) so the lab's expiry wait stays fast.

### What to look for

In the starter run, the first output line shows all 20 warm-up TTLs clustered within a few milliseconds, and filtering the Commands tab on client `eventdb` shows roughly 220 `HGETALL` queries (20 for warm-up + ~200 for the burst). After your fix, the warm-up TTL range spans over 1,000 ms, `SET rebuild:... NX` succeeds once per key during the burst while other readers loop on `GET`, and total `eventdb` queries drop to around 40.
