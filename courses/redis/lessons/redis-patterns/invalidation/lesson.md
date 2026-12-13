---
title: Stale after update
summary: Delete-on-write leaves a window where a slow reader puts the old row back into the cache. Close it so an update is never undone.
kind: code
minutes: 8
stage: failure
concepts: [cache-invalidation]
assumes: [Cache-aside]
sources:
- "target/redis/src/db.c#unlinkCommand"
- "target/redis/src/db.c#delGenericCommand"
- "target/redis/src/eval.c#evalGenericCommand"
runtime: {timeout: 30, env: {MALLOC_ARENA_MAX: "2"}}  # threads within the memory limit
redis:
  topology: standalone
  seed:
  - [HSET, "db:event:1", title, "Night Shift", price, "40", version, "1"]
  - [HSET, "db:event:2", title, "Brass Tacks", price, "55", version, "1"]
  - [HSET, "db:event:3", title, "Low Tide", price, "30", version, "1"]
  - [HSET, "db:event:4", title, "The Quiet Hours", price, "35", version, "1"]
  - [HSET, "db:event:5", title, "Paper Moons", price, "60", version, "1"]
  - [HSET, "db:event:7", title, "Velvet Static", price, "45", version, "1"]
checks:
- id: fresh
  type: value
  title: "After the race, `cache:event:7` holds the new price, 55"
  key: "cache:event:7"
  equals: "~price\\W+55\\b"
  fail: "`cache:event:7` doesn't hold price 55: either nothing cached the event after the update, or the cache serves a row that the database no longer has."
  hint: "Read the Commands tab in time order: the visitor's `HGETALL db:event:7`, the box office's update and DEL, then the visitor's write of the row it read 300 ms earlier."
- id: shown
  type: report
  title: Visitors after the update are shown 55
  json: {final_price: "55"}
- id: still-caching
  type: commands
  title: The cache still absorbs repeated reads (at most 8 database queries)
  cmd: HGETALL
  client: eventdb
  count: {min: 6, max: 8}
  hint: "Not caching event 7 at all, or skipping the cache after updates, makes the race go away by giving up the cache."
- id: ttl
  type: keys
  title: "Every `cache:event:*` key has a TTL"
  pattern: "cache:event:*"
  ttl: {min: 1, max: 86400}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Deleting first, writing the new value instead of deleting, or storing with `SET NX`: try each against the timeline above. The old row still arrives last."
- "The row carries a `version`. If the writer records the newest version in Redis before deleting, a reader can tell that what it read is older."
- "The reader's check and its SET must be one step, or the update can land between them: a short Lua script that compares versions and then SETs."
---

The standard way to keep a cache fresh is **delete on write**: when the box office raises an event's price from 45 to 55, it updates the database and runs `DEL cache:event:7` so the next visitor loads the new price. Most of the time, it works. Then a customer complains they saw the old price five minutes *after* the update—and every refresh keeps showing 45.

Nothing threw an error. A visitor who missed the cache just before the update was still waiting on a slow database query when the price changed:

```text
Reader (slow miss)                Writer (box office)
GET cache:event:7 -> nil
fetch_event(7) -> reads v1 (45)
  ... query takes 300 ms ...      update_event(7, price="55")
                                  (DB is now v2, price 55)
                                  DEL cache:event:7
  ... query returns v1 (45)
SET cache:event:7 <v1, 45>        stale row is back for 300 s
```

The database says 55, the cache says 45, and every visitor sees the wrong price until the 300-second TTL expires. Because the vulnerable window lasts as long as a database query, this race rarely shows up in local tests and strikes hardest under production load—or when reads come from a lagging read replica.

### Fixes that look right but still lose the race

Before jumping to a solution, check the usual instincts against the timeline above:

- **Updating the cache instead of deleting it.** If the writer calls `SET cache:event:7 <v2, 55>`, the slow reader's `SET <v1, 45>` still arrives 200 ms later and overwrites it.
- **Using `SET NX` when filling the cache.** The writer ran `DEL`, so the key is absent when the slow reader finishes; `SET NX` succeeds and still writes the stale row.
- **Deleting the cache *before* updating the database.** Now any reader that misses between the `DEL` and the database commit loads v1 and caches it immediately.

### Closing the window with versions and an atomic check

Every row in `eventdb` carries a monotonically increasing `version` field that `update_event` increments and returns. That gives us an unambiguous ordering between reads and writes:

1. **The writer announces the new version before deleting the page.** After `eventdb.update_event` returns the new version (say `2`), the writer stores it at `cache:version:7` (with a TTL longer than `CACHE_TTL`) and then deletes `cache:event:7`.
2. **The reader only populates the cache if its row is not older than the announced version.** Comparing `row["version"]` against `cache:version:7` and calling `SET` must happen as one atomic step on Redis—otherwise an update could land between the check and the write. A short Lua script via `r.register_script(...)` guarantees no other command interleaves:

```lua
local newest = tonumber(redis.call('GET', KEYS[2]) or '0')
if tonumber(ARGV[2]) < newest then
  return 0
end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[3])
return 1
```

In `redis-py`, you register the script once and invoke it with `keys=[cache_key, version_key]` and `args=[payload, version, ttl]`:

```python
fill = r.register_script(LUA_SOURCE)
stored = fill(keys=[key, f"cache:version:{event_id}"],
              args=[json.dumps(row), row.get("version", 0), CACHE_TTL])
```

When the slow reader finishes with v1, `cache:version:7` is already `2`, so the script returns `0` and refuses to write the stale row. The next visitor misses, reads v2 from the database, passes the check (`2 >= 2`), and caches price 55.

> [!NOTE]
> Two other production patterns also close this window: **cache leases** (a missing reader takes a lease token that the writer deletes on update, and the reader only fills if its lease still exists) and **delayed double delete** (the writer deletes, sleeps longer than the slowest possible query, and deletes again—simpler, but fragile if a query ever exceeds your sleep estimate). Note also that `UNLINK` removes a key immediately just like `DEL` (it only frees memory asynchronously), so swapping `DEL` for `UNLINK` does not affect this race.

## Common traps

- **Skipping the cache to hide the race.** Refusing to cache event 7 (or bypassing the cache after updates) makes the price test pass but defeats the entire point of caching.
- **Checking the version in Python before calling `SET`.** `GET cache:version:7`, compare in Python, then `SET` is two round trips; a concurrent update can slip right between them.
- **Deleting `cache:event:7` *before* writing `cache:version:7`.** Always publish the new version first so no reader can slip into the gap between `DEL` and the version bump.

## Try it

`eventdb.py` provides `update_event(event_id, **fields)`, which updates the row, increments its `version`, and returns that new version; each `fetch_event` call takes 300 ms. In `main.py`, visitors first warm events `1` to `5`, then a reader misses on event `7` while `update_price(7, "55")` runs 100 ms into its query, followed by three more visitors reading event `7`.

Run the starter first to watch the stale price `45` get cached after the update. Then update `get_event` and `update_price` (leaving the traffic harness below them untouched) so that:

1. `update_price` records the new version in Redis before deleting `cache:event:<id>`.
2. `get_event` uses an atomic Lua script to store the row (with a TTL) only when its version is at least as new as the recorded version.
3. After the race, `cache:event:7` holds price `55`, subsequent visitors see `55`, and repeated reads still hit the cache (at most 8 total `eventdb` queries).

### What to look for

In the starter run, follow the Commands tab from the visitor's `HGETALL db:event:7` downward: you will see the box office's update and `DEL`, followed 200 ms later by the slow visitor's `SET` putting `45` back into `cache:event:7`. After your fix, the slow visitor's script returns `0` and leaves `cache:event:7` empty; the next visitor loads v2 from `eventdb`, caches `55`, and the remaining visitors hit the cache.
