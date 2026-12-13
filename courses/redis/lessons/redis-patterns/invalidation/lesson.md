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

Cache-aside with **delete on write** looks safe: when the price changes, update the
database and delete the cached page, and the next reader loads the new row. It is almost
always right. The exception is a reader that was already halfway through a miss when the
update happened:

```text
reader                           writer (box office)
GET cache:event:7 -> nil
query db: row v1, price 45 ...
                                 update db: price 55, v2
                                 DEL cache:event:7
... query returns (v1)
SET cache:event:7 <price 45>     the old row is back, for the
                                 whole TTL (here 300 s)
```

Nothing failed and nothing errored. The database says 55, the cache says 45, and every
visitor sees 45 until the key expires. The window is the length of a query, so it is rare
on a quiet day and common under load, exactly when queries are slow. Reading from a replica
that lags makes the window wider still.

### Ideas that don't close it

- **Write the new value into the cache instead of deleting.** The slow reader's SET still
  arrives later and overwrites it.
- **`SET NX` when filling.** The writer's DEL made the key absent, so NX succeeds.
- **Delete before updating the database.** The reader can query between the DEL and the
  update.

### Ideas that do

- **Versions.** Rows carry a version that each update increments. The writer records the
  newest version in Redis (`cache:version:7`) *before* deleting the page. A reader stores
  its row only if the row's version is at least the recorded one. The comparison and the
  SET must be one atomic step, so they go in a short Lua script:

  ```lua
  local newest = tonumber(redis.call('GET', KEYS[2]) or '0')
  -- a row read before the update: don't store it
  if tonumber(ARGV[2]) < newest then return 0 end
  redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[3])
  return 1
  ```

- **Leases.** A reader that misses takes a token (`SET lease:event:7 <token> NX PX ...`);
  the writer deletes the lease along with the page, and the reader stores its row only if its
  lease is still there (again in one script).
- **Delayed double delete.** The writer deletes, waits longer than the slowest query, and
  deletes again. Simple, but only as good as your guess at "the slowest query".

`DEL` and `UNLINK` both remove the key at once for every client; `UNLINK` frees the memory
in a background thread, which matters for big values, not for this race.

### The task

`eventdb.py` now has `update_event(id, **fields)`, which returns the row's new version, and
its queries take 300 ms. `main.py` reproduces the timeline above on event 7: a visitor
misses, the price changes from 45 to 55 100 ms into their query, and then three more
visitors read the page. Change `get_event` and `update_price` so that:

- after the race, `cache:event:7` holds the row with price 55, and visitors see 55,
- the cache still serves repeated reads (no more than 8 database queries in the run),
- every cached page still has a TTL.

## Common traps

- **Giving up the cache to dodge the race.** Not filling after an update, or caching only
  rows that were never updated, passes a correctness test and loses the cache.
- **A check and a SET in two round trips.** `GET cache:version:7`, compare in Python, then
  `SET`: the update can land between the two.

## Try it

Run the starter and read the Commands tab from the visitor's `HGETALL db:event:7` down.
Then make the fix and run again.

### What to look for

With the starter, the last write to `cache:event:7` comes from the visitor's connection
after the box office's DEL, and the Keys tab shows price 45. With the fix, that late write
is refused (your script returns 0), the next visitor's miss loads version 2, and the page
holds 55.
