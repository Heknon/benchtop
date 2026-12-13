---
title: Big keys
summary: One hash with 200,000 fields freezes every client when it is read or deleted in one command. Find it by size, read it in pages, delete it in the background.
kind: code
minutes: 9
stage: failure
concepts: [big-keys, unlink-lazyfree, slowlog-latency]
assumes: [Measuring memory]
sources:
- "target/redis/src/lazyfree.c#freeObjAsync"
- "target/redis/src/slowlog.c#slowlogPushEntryIfNeeded"
- "target/redis/src/object.c#memoryCommand"
- "target/redis/redis.conf:1302"
- "target/redis/redis.conf:1905"
- "docs/evidence/memory.py"
runtime: {timeout: 40}
redis:
  topology: standalone
  seed:
  - {gen: hash, key: "export:2026-06", count: 300}
  - {gen: hash, key: "export:2026-07", count: 250}
  - {gen: hash, key: "export:2026-08", count: 400}
  - {gen: hash, key: "export:2026-09", count: 350}
  - {gen: hash, key: "export:2026-10", count: 500}
  - {gen: hash, key: "export:2026-11", count: 200000}
checks:
- id: slowlog
  type: slowlog
  title: Nothing your job sent was slow enough for SLOWLOG (10 ms)
  count: {max: 0}
  hint: "Every entry here froze every other client of this Redis for that long. Which of your commands does work proportional to the size of the key?"
- id: no-keys
  type: commands
  title: The exports were found without KEYS
  cmd: KEYS
  count: {max: 0}
  hint: "KEYS walks the whole keyspace in one command: harmless on this lab's six keys, a freeze of its own on an instance with millions. SCAN with MATCH visits it a few keys at a time."
- id: no-hgetall
  type: commands
  title: The big export is never read in one HGETALL
  cmd: [HGETALL, HVALS, HKEYS]
  args: ["export:2026-11"]
  count: {max: 0}
  hint: "Read it in pages: HSCAN returns a slice of the fields per call, with a cursor for the next one."
- id: no-del
  type: commands
  title: The big export is never removed with DEL
  cmd: DEL
  args: ["export:2026-11"]
  count: {max: 0}
  hint: "DEL frees all 200,000 fields before it replies. There is a command that unlinks the key at once and frees the memory in a background thread."
- id: report
  type: report
  title: "Your report names the big export, its 200,000 fields and their total"
  json: {big_key: "export:2026-11", fields: 200000, total: 19999900000}
  hint: "If the total is wrong, check that every field was read exactly once; HSCAN may return a field twice only while the hash is being changed."
- id: gone
  type: keys
  title: The big export is gone
  pattern: "export:2026-11"
  absent: true
- id: others
  type: keys
  title: The five other exports are still there
  pattern: "export:*"
  count: 5
  hint: "Only the big one is to be removed."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Run the starter, then open the SLOWLOG check's message: it names the slowest command and how long the server was stuck on it."
- "Finding the biggest key doesn't need its contents: `MEMORY USAGE` samples a few fields, and SCAN visits the keys a few at a time."
- "`hscan_iter(key, count=1000)` yields every field in pages of about a thousand; `unlink(key)` deletes without waiting for the memory to be freed."
---

Every night at 02:00, a cleanup job archives gigtix's monthly ticket exports and deletes
the largest one. Every night at 02:00, p99 latency spikes across the entire site — every
endpoint stalls for tens of milliseconds, sometimes twice in a row. Network dashboards are
clean, because the stall is happening inside Redis itself.

## Why one big key freezes every client

Redis executes commands sequentially on a single main thread. That design eliminates lock
contention and makes O(1) operations (`GET`, `HSET`, `INCR`) finish in microseconds. The
trade-off is that any O(N) command touching hundreds of thousands of elements hogs that
thread from start to finish while every other client queues behind it:

```text
Single Redis command thread:

With HGETALL / DEL:
[GET][GET][===== HGETALL (40 ms) =====][=== DEL (27 ms) ===]
          ^ every other client stalls behind this ^

With HSCAN + UNLINK:
[GET][HSCAN][GET][HSCAN][GET][UNLINK <1ms][GET][GET]
                                   │
                                   ▼ (background thread)
                             [free 200,000 fields]
```

A **big key** — a hash, set, list, or sorted set with hundreds of thousands of elements —
turns routine operations into global pauses. On a 200,000-field hash:

| Command | Typical main-thread time | What happens |
|---|---|---|
| `HGETALL` | ~40 ms | allocates and serializes every field and value in one reply |
| `DEL` | ~27 ms | frees all 200,000 allocations synchronously before replying |
| `HSCAN ... COUNT 1000` | < 1 ms per call | returns one page and a cursor; other clients interleave between calls |
| `UNLINK` | < 1 ms | unlinks the key immediately; a background thread frees the memory |
| `MEMORY USAGE` | < 1 ms | estimates size from 5 sampled elements by default |

At a million fields, `DEL` can stall the server for nearly 200 ms while `UNLINK` still
returns in under a millisecond.

## Spotting stalls with `SLOWLOG`

Redis records any command whose server-side execution exceeds `slowlog-log-slower-than`
microseconds (10,000 µs, or 10 ms, by default):

```text
SLOWLOG GET 10
1) 1) (integer) 14          entry id
   2) (integer) 1765501201  unix timestamp
   3) (integer) 42041       execution time in microseconds (~42 ms)
   4) 1) "HGETALL"          command and arguments
      2) "export:2026-11"
```

Because `SLOWLOG` measures server execution time only (excluding network and client
queueing), a `SLOWLOG` entry that lines up with a site-wide latency spike points straight
at the offending command and key.

## Safe patterns for large keys

- **Discover keys without `KEYS`.** `KEYS export:*` scans the entire keyspace in one
  blocking pass. Use `SCAN` (`r.scan_iter(match="export:*", count=100)`) to walk keys in
  small batches, and `r.memory_usage(key)` or `r.hlen(key)` to find the largest key
  without fetching its contents.
- **Paginate reads with `HSCAN`.** `r.hscan_iter(key, count=1000)` yields `(field, value)`
  pairs a page at a time so other clients' commands interleave cleanly between pages.
  Keep `COUNT` modest (a few hundred to ~1,000); setting `COUNT` to a million turns
  `HSCAN` back into a blocking `HGETALL`.
- **Delete asynchronously with `UNLINK`.** `r.unlink(key)` removes the key name from the
  keyspace immediately and, when the object has more than 64 elements, hands deallocation
  to Redis's lazy-free background thread (`freeObjAsync`). `DEL` always frees
  synchronously unless `lazyfree-lazy-user-del yes` is enabled (it defaults to `no`).

> [!TIP]
> The best long-term fix is upstream: bound key sizes in your data model (shard by day,
> event, or hash bucket) so no single key grows to hundreds of thousands of elements.

## Common traps

- **Calling `HGETALL` just to count fields.** `HLEN` is O(1) and `MEMORY USAGE` samples
  five fields — neither blocks the server or transfers megabytes over the wire.
- **Assuming `DEL` and `UNLINK` perform the same.** They leave the keyspace in the exact
  same state, but `DEL` blocks the command thread while freeing every element.
- **Passing a huge `COUNT` to `HSCAN`.** `COUNT` is a per-call work hint; making it too
  large defeats pagination and puts the command right back into `SLOWLOG`.

## Try it

This lab's Redis holds six `export:*` hashes; one of them (`export:2026-11`) has 200,000
fields. `main.py` finds the largest export, sums all its values, and deletes it — currently
using `KEYS`, two `HGETALL` calls, and `DEL`.

1. Run the starter and inspect the `SLOWLOG` check output and the Commands tab to see the
   blocking commands.
2. Replace `r.keys(...)` and the sizing `r.hgetall(...)` with `r.scan_iter(...)` and
   `r.memory_usage(...)` (or `r.hlen(...)`).
3. Stream the big export's fields and values using `r.hscan_iter(big, count=1000)` to
   compute `fields` and `total`.
4. Replace `r.delete(big)` with `r.unlink(big)` so deallocation happens off the main
   thread, leaving the other five `export:*` keys untouched.

### What to look for

The starter triggers multiple `SLOWLOG` entries of tens of milliseconds each. Your updated
program leaves zero `SLOWLOG` entries, issues `SCAN`, `MEMORY USAGE`, paginated `HSCAN`
calls, and one `UNLINK`, and prints the JSON report with `big_key: "export:2026-11"`,
`fields: 200000`, and `total: 19999900000`.

