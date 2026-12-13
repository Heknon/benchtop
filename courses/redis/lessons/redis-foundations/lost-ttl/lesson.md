---
title: The TTL that disappeared
summary: A price updater rewrites cached pages and they stop expiring. Find out why, and write values without losing their TTL.
kind: code
minutes: 8
stage: failure
concepts: [ttl-expiry, cache-aside]
assumes: [Keys that expire]
sources:
- "target/redis/src/t_string.c#setGenericCommand"
- "docs/evidence/basics.py"
runtime: {timeout: 20}
redis:
  topology: standalone
  seed:
  - [SET, "cache:event:0", '{"event": 0, "name": "Gig 0", "price": 40}', EX, 300]
  - [SET, "cache:event:1", '{"event": 1, "name": "Gig 1", "price": 40}', EX, 300]
  - [SET, "cache:event:2", '{"event": 2, "name": "Gig 2", "price": 40}', EX, 300]
  - [SET, "cache:event:3", '{"event": 3, "name": "Gig 3", "price": 40}', EX, 300]
  - [SET, "cache:event:4", '{"event": 4, "name": "Gig 4", "price": 40}', EX, 300]
  - [SET, "cache:event:5", '{"event": 5, "name": "Gig 5", "price": 40}', EX, 300]
  - [SET, "cache:event:6", '{"event": 6, "name": "Gig 6", "price": 40}', EX, 300]
  - [SET, "cache:event:7", '{"event": 7, "name": "Gig 7", "price": 40}', EX, 300]
  - [SET, "cache:event:8", '{"event": 8, "name": "Gig 8", "price": 40}', EX, 300]
  - [SET, "cache:event:9", '{"event": 9, "name": "Gig 9", "price": 40}', EX, 300]
  - [SET, "cache:event:10", '{"event": 10, "name": "Gig 10", "price": 40}', EX, 300]
  - [SET, "cache:event:11", '{"event": 11, "name": "Gig 11", "price": 40}', EX, 300]
  - [SET, "cache:event:12", '{"event": 12, "name": "Gig 12", "price": 40}', EX, 300]
  - [SET, "cache:event:13", '{"event": 13, "name": "Gig 13", "price": 40}', EX, 300]
  - [SET, "cache:event:14", '{"event": 14, "name": "Gig 14", "price": 40}', EX, 300]
  - [SET, "cache:event:15", '{"event": 15, "name": "Gig 15", "price": 40}', EX, 300]
  - [SET, "cache:event:16", '{"event": 16, "name": "Gig 16", "price": 40}', EX, 300]
  - [SET, "cache:event:17", '{"event": 17, "name": "Gig 17", "price": 40}', EX, 300]
  - [SET, "cache:event:18", '{"event": 18, "name": "Gig 18", "price": 40}', EX, 300]
  - [SET, "cache:event:19", '{"event": 19, "name": "Gig 19", "price": 40}', EX, 300]
  - [SET, "cache:event:20", '{"event": 20, "name": "Gig 20", "price": 40}', EX, 300]
  - [SET, "cache:event:21", '{"event": 21, "name": "Gig 21", "price": 40}', EX, 300]
  - [SET, "cache:event:22", '{"event": 22, "name": "Gig 22", "price": 40}', EX, 300]
  - [SET, "cache:event:23", '{"event": 23, "name": "Gig 23", "price": 40}', EX, 300]
  - [SET, "cache:event:24", '{"event": 24, "name": "Gig 24", "price": 40}', EX, 300]
  - [SET, "cache:event:25", '{"event": 25, "name": "Gig 25", "price": 40}', EX, 300]
  - [SET, "cache:event:26", '{"event": 26, "name": "Gig 26", "price": 40}', EX, 300]
  - [SET, "cache:event:27", '{"event": 27, "name": "Gig 27", "price": 40}', EX, 300]
  - [SET, "cache:event:28", '{"event": 28, "name": "Gig 28", "price": 40}', EX, 300]
  - [SET, "cache:event:29", '{"event": 29, "name": "Gig 29", "price": 40}', EX, 300]
  - [SET, "cache:event:30", '{"event": 30, "name": "Gig 30", "price": 40}', EX, 300]
  - [SET, "cache:event:31", '{"event": 31, "name": "Gig 31", "price": 40}', EX, 300]
  - [SET, "cache:event:32", '{"event": 32, "name": "Gig 32", "price": 40}', EX, 300]
  - [SET, "cache:event:33", '{"event": 33, "name": "Gig 33", "price": 40}', EX, 300]
  - [SET, "cache:event:34", '{"event": 34, "name": "Gig 34", "price": 40}', EX, 300]
  - [SET, "cache:event:35", '{"event": 35, "name": "Gig 35", "price": 40}', EX, 300]
  - [SET, "cache:event:36", '{"event": 36, "name": "Gig 36", "price": 40}', EX, 300]
  - [SET, "cache:event:37", '{"event": 37, "name": "Gig 37", "price": 40}', EX, 300]
  - [SET, "cache:event:38", '{"event": 38, "name": "Gig 38", "price": 40}', EX, 300]
  - [SET, "cache:event:39", '{"event": 39, "name": "Gig 39", "price": 40}', EX, 300]
  - [SET, "cache:event:40", '{"event": 40, "name": "Gig 40", "price": 40}', EX, 300]
  - [SET, "cache:event:41", '{"event": 41, "name": "Gig 41", "price": 40}', EX, 300]
  - [SET, "cache:event:42", '{"event": 42, "name": "Gig 42", "price": 40}', EX, 300]
  - [SET, "cache:event:43", '{"event": 43, "name": "Gig 43", "price": 40}', EX, 300]
  - [SET, "cache:event:44", '{"event": 44, "name": "Gig 44", "price": 40}', EX, 300]
  - [SET, "cache:event:45", '{"event": 45, "name": "Gig 45", "price": 40}', EX, 300]
  - [SET, "cache:event:46", '{"event": 46, "name": "Gig 46", "price": 40}', EX, 300]
  - [SET, "cache:event:47", '{"event": 47, "name": "Gig 47", "price": 40}', EX, 300]
  - [SET, "cache:event:48", '{"event": 48, "name": "Gig 48", "price": 40}', EX, 300]
  - [SET, "cache:event:49", '{"event": 49, "name": "Gig 49", "price": 40}', EX, 300]
checks:
- id: updated
  type: value
  title: "The cached pages show the new price, 44"
  key: cache:event:7
  equals: '~"price": ?44\b'
- id: new-page
  type: value
  title: "Event 50 is cached with the new price too"
  key: cache:event:50
  equals: '~"price": ?44\b'
- id: ttl
  type: keys
  title: Every cached page still expires within 5 minutes
  pattern: "cache:event:*"
  count: 51
  ttl: {min: 1, max: 300}
  hint: "Look at the Keys tab: which pages have no TTL now, the old ones, the new one, or both?"
- id: no-expire
  type: commands
  title: No page was rewritten first and given an expiry afterwards
  cmd: [EXPIRE, PEXPIRE, EXPIREAT, PEXPIREAT]
  args: ["~^cache:"]
  count: {max: 0}
  fail: Your program wrote cached pages and then set their expiry with a separate command.
  hint: A crash between the two leaves a page that never expires. SET has options for both cases.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Run the starter and look at the TTL column in the Keys tab, before and after: the seed gave every page 300 s."
- "A plain SET replaces the whole key, expiry included. SET has an option that keeps the current TTL."
- "That option only keeps a TTL the key already has. What does event 50, which wasn't cached, end up with?"
---

A ticketing site caches rendered event pages in Redis for five minutes
(`cache:event:<id>`, stored as a JSON string with `EX 300`). When ticket prices change,
an updater job reads the cached page, updates the price, and writes it back so visitors
see the new price right away. A week later, Redis memory is packed with cached pages
that never expire, and half of them show stale data from days ago.

### Why the TTL disappeared

In Redis, an expiry is attached to the **key entry**, not the value inside it — and a
plain `SET` **replaces the entire key**, wiping any previous metadata along with its
TTL:

```text
  Command                          TTL after
  ---------------------------------------------
  SET cache:event:7 <json> EX 300   300
  SET cache:event:7 <new json>       -1  (wiped!)
  SET cache:event:7 <new> KEEPTTL   300  (kept)
  INCR views:7                      300  (kept)
```

The rule is consistent across Redis:

- **Commands that mutate a value in place** (`INCR`, `APPEND`, `HSET`, `LPUSH`, `SADD`)
  preserve the key's existing TTL.
- **Commands that replace the whole key** (`SET`, `GETSET`, or `RENAME` onto an existing
  target key) discard the old TTL unless you explicitly tell Redis what to do with it.

### Updating a string without losing its expiry

`SET` gives you two ways to keep an expiry intact in a single atomic command:

| `SET` option | Effect on the key's TTL |
|---|---|
| `ex=seconds` / `px=ms` | Sets a fresh lifetime from now |
| `keepttl=True` (`KEEPTTL`) | Preserves the key's current TTL; if it had none, it still has none |
| *(omitted)* | Removes the TTL — the key now lives forever (`-1`) |

```python
# Keep the remaining time on an existing cache entry:
r.set(key, payload, keepttl=True)

# Or assign a fresh 5-minute lifetime (e.g. for a brand-new cache entry):
r.set(key, payload, ex=300)
```

Which option you choose depends on what the write means. A small in-place patch to an
already-cached page usually wants `keepttl=True` so it still expires on its original
schedule; populating a cache miss needs `ex=300` so the new key actually gets an
expiry.

## Common traps

- **Using `keepttl=True` on a key that didn't exist.** `KEEPTTL` preserves whatever
  expiry the key had — and for a brand-new key, that is "no expiry". A cache miss
  written with `keepttl=True` ends up with `TTL == -1` and lives forever.
- **Calling `SET` then `EXPIRE`.** Splitting the write and expiry into two commands
  creates a crash window between them; if the worker dies in the gap, the page never
  expires.

## Try it

Before the run, events `0` through `49` are cached in Redis with a 300-second TTL, while
event `50` is brand new and not cached yet. `main.py` loops over events `0` through `50`
and calls `update_price(event_id, 44)`, which currently uses a plain `r.set(...)` and
strips every TTL.

Update `update_price` so that every `cache:event:*` key (both the 50 existing ones and
the newly cached event `50`) holds price `44`, still expires within 300 seconds, and is
written in a single `SET` command with no separate `EXPIRE`.

### What to look for

The starter prints `51 cached events will never expire`; your fixed version should print
`0 cached events will never expire`. In the **Keys** tab, all 51 `cache:event:*` keys
should show a TTL between `1` and `300` seconds.

