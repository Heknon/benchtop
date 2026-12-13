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

Every night at 02:00 a cleanup job archives gigtix's monthly ticket exports and removes
the biggest. Every night at 02:00 the site's latency graph shows a spike: every page,
every service, for a few tens of milliseconds, sometimes twice. The network team finds
nothing, because there is nothing to find on the network.

Redis executes commands one at a time on one thread. A command that touches every element
of a key holds that thread until it is done, and every other client's command waits in
line behind it. Most keys are small enough that this never matters. A **big key**, a hash,
set, list or sorted set with hundreds of thousands of elements, turns ordinary commands
into stalls:

| On a 200,000-field hash (this lab) | Server time | Why |
|---|---|---|
| `HGETALL` | about 40 ms | builds one reply with every field and value |
| `DEL` | about 27 ms | frees 200,000 allocations before replying |
| `HSCAN ... COUNT 1000` | well under 1 ms per call | a slice of the table and a cursor |
| `UNLINK` | under 1 ms | removes the key; a background thread frees it |
| `MEMORY USAGE` | under 1 ms | estimates from 5 sampled fields |

On a million-field hash the evidence run measured `DEL` at 182 ms and `UNLINK` at
0.94 ms.

### Finding slow commands: SLOWLOG

Redis records every command whose execution took longer than `slowlog-log-slower-than`
microseconds (10,000, so 10 ms, by default) in an in-memory log:

```text
SLOWLOG GET 10
1) 1) (integer) 14          id
   2) (integer) 1765501201  when (unix time)
   3) (integer) 42041       how long, in microseconds
   4) 1) "HGETALL"          the command and its first arguments
      2) "export:2026-11"
```

The duration is server time only: network and queueing are not in it, which is exactly
what makes it useful. A spike every client sees, plus a SLOWLOG entry at the same moment,
names the command and the key. `INFO commandstats` gives per-command totals over time.

### Working with a big key without blocking

- **Find it by size, not by content.** `SCAN` with a `MATCH` pattern walks the keyspace a
  batch at a time; `MEMORY USAGE` sizes each key from a sample. `redis-cli --bigkeys` and
  `--memkeys` do the same thing from the command line.
- **Read it in pages.** `HSCAN`, `SSCAN` and `ZSCAN` return a slice and a cursor; a
  `COUNT` of a few hundred to a thousand keeps each call short. (A `COUNT` of a million is
  an `HGETALL` with extra steps.)
- **Delete it in the background.** `UNLINK` removes the key from the keyspace at once and,
  for values with more than 64 elements, hands the freeing to a background thread
  (`freeObjAsync` in `lazyfree.c`). `DEL` does the freeing before replying, unless the
  server runs with `lazyfree-lazy-user-del yes`, which is `no` by default.

The best fix is upstream: don't let one key grow without bound. Split by month, by event,
by hash bucket, so that no single key needs this treatment.

### The task

The run's Redis holds six `export:*` hashes; one of them has 200,000 fields. `main.py`
finds the biggest, adds up its values for the archive, and deletes it, in a way that stalls
the server three times. Rewrite it so that:

- nothing it sends shows up in SLOWLOG;
- it reports the big export's name, its number of fields and the total of its values as
  one JSON line, as the starter does;
- the big export is gone and the other five are untouched.

## Common traps

- **`HGETALL` to count fields.** `HLEN` is O(1); `MEMORY USAGE` gives size. Neither needs
  the contents.
- **`DEL` because it looks the same as `UNLINK`.** Same result in the keyspace, very
  different time on the server's only command thread.
- **Paging with an enormous `COUNT`.** The point of paging is short commands.

## Try it

Run the starter and read the SLOWLOG goal's message and the Commands tab. Then change one
step at a time: finding, reading, deleting.

### What to look for

The starter leaves three SLOWLOG entries of tens of milliseconds each. A good run leaves
none, sends a few hundred HSCAN calls instead of one HGETALL, and ends with one UNLINK.
