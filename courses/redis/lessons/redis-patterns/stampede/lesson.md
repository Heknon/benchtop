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

A page that is read 200 times a second is cached for a few seconds. When its key expires,
the next read misses and queries the database. So does every other read that arrives
before the first one has put the page back, and a query takes 100 ms. In those 100 ms, 20
readers have missed and 20 queries are running for the same row. That is a **cache
stampede** (also called dogpiling): the cache works except at the moment it matters most.

It gets worse when many pages were cached at the same moment, after a deploy, a restart or
a warm-up job. With the same TTL they also expire at the same moment, and the database
gets every page's stampede at once. On this lab, 1,000 reads of 50 keys that had just
expired made 686 database calls instead of 50 (`docs/evidence/client_patterns.out`).

```text
t=0       warm-up: SET cache:event:1..20 EX 3     all at once
t=3.000   all 20 keys expire together
t=3.001   200 readers: GET -> nil, 200 database queries
t=3.100   200 SETs of the same 20 pages
```

### Two fixes, for two problems

**One rebuild per key.** The first reader to miss takes a short lock, rebuilds, and
releases it. The others see the lock is taken, wait a little and read the cache again:

```python
if r.set(f"rebuild:{key}", "1", nx=True, px=2000):  # 1 reader
    ...query, SET the page, DEL the lock...
else:
    time.sleep(0.02)     # then GET the page again
```

The lock has a TTL (`px=2000`) so that a reader that crashes mid-rebuild doesn't leave a
lock behind that stops everyone from rebuilding. The waiters need a limit too: if no page
appears after a couple of seconds, a waiter queries the database itself rather than
hanging.

**Spread the expiry.** Add a random part to each TTL (**jitter**), so pages written
together expire over a window instead of the same millisecond. Jitter doesn't stop one hot
key's stampede; the lock does. The lock doesn't stop the database getting 20 rebuilds in
the same instant; jitter does.

A third family keeps serving the old value while one reader refreshes it ahead of expiry
(a logical expiry stored next to the value, or refreshing early with some probability).
It needs the same "only one refresher" rule.

### The task

`main.py` warms 20 pages, waits until they have all expired, then starts 200 readers at
the same instant (10 per page). The database query takes 100 ms. Change `get_event` so
that:

- each expired page is rebuilt by one reader while the others wait for it (at most 50
  database queries in the whole run),
- every reader still gets its page, without errors,
- pages cached together get TTLs at least 1 s apart (keep them between 3 and 5 s, so the
  run's wait stays short),
- any lock key you create has a TTL.

Leave the traffic part of `main.py` as it is: it prints the report the checks read.

## Common traps

- **A lock with no TTL.** The first crash during a rebuild blocks that page until someone
  deletes the key by hand.
- **Waiting for ever.** If the rebuilder dies, waiters that loop without a limit hang the
  request. Bound the wait.
- **Not reading the cache again once you hold the lock.** The reader before you may have
  rebuilt the page and released the lock between your GET and your `SET NX`; rebuilding it
  again is one more query for nothing, and with 200 readers it happens often.
- **Jitter alone.** It spreads 20 pages over 2 seconds, but each page still gets 10
  simultaneous rebuilds.

## Try it

Run the starter and filter the Commands tab on client `eventdb`. Then add the lock, run
again, and add the jitter.

### What to look for

With the starter, the burst sends a query per reader. With the lock, `SET rebuild:... NX`
returns OK once per page and nil for the others, and the `eventdb` rows drop to one per page
after the warm-up. The first output line shows the TTLs the warm-up left: one value repeated
20 times, or a range.
