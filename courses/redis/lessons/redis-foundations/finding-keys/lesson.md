---
title: Finding keys without stopping the server
summary: Count matching keys among 200,000 with SCAN instead of KEYS, and keep calling it until the cursor says it is done.
kind: code
minutes: 8
stage: failure
concepts: [keys-vs-scan, key-naming, slowlog-latency]
assumes: [Your first keys]
sources:
- "target/redis/src/db.c#scanGenericCommand"
- "target/redis/src/db.c#keysCommand"
- "target/redis/src/slowlog.c#slowlogPushEntryIfNeeded"
- "docs/evidence/basics.py"
runtime: {timeout: 40}
redis:
  topology: standalone
  config: {slowlog-log-slower-than: 5000}
  seed:
  - {gen: strings, pattern: "session:{i}", value: "user-{i}", count: 199880}
  - {gen: strings, pattern: "hold:event:{i}", value: "seat-{i}", count: 120}
checks:
- id: no-keys
  type: commands
  title: The program never sent KEYS
  cmd: KEYS
  count: {max: 0}
  fail: Your program sent KEYS, which walks every key in one command while every other client waits.
- id: count
  type: report
  title: Your report counts every seat hold
  compare: {holds: {keys: "hold:*"}}
  hint: "One SCAN call looks at a slice of the keyspace (about COUNT keys) and returns a cursor. You are done only when the cursor comes back as 0."
- id: slowlog
  type: slowlog
  title: No command from this run took more than 5 ms
  count: {max: 0}
  hint: "A SCAN with a very large COUNT is one long command again."
- id: scan
  type: commands
  title: The program walked the keyspace with SCAN
  cmd: SCAN
  count: {min: 2}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Look at the SLOWLOG check and the Commands tab: how long did the starter's one command take?"
- "`r.scan(cursor, match='hold:*', count=1000)` returns a new cursor and a batch, which can be empty while matches remain. `r.scan_iter(...)` loops for you."
- "Compare a COUNT of 10, 1,000 and 200,000: how many round trips, and how long does each SCAN take?"
---

`KEYS hold:*` feels harmless on a laptop with a few hundred keys. Ship it to
production, and it turns into a site-wide outage. Over a million keys, a single `KEYS`
call can block Redis for 175 ms just to return 11 matches. Because Redis runs one
command at a time, every login, cart read, and checkout request stalls behind it:

```text
  KEYS (blocks everyone):
  [============== KEYS hold:* (175 ms) ==============][GET]

  SCAN (short slices, other clients run in between):
  [SCAN][GET][SET][SCAN][GET][INCR][SCAN][GET]...
```

### Walking the keyspace incrementally with `SCAN`

`SCAN cursor MATCH pattern COUNT n` inspects roughly `n` slots of Redis's internal hash
table, returns the matching keys from that slice plus a new cursor, and immediately
yields the command loop back to other clients.

You start at cursor `0` and keep passing back the cursor Redis returns until it hands
back `0` again:

```text
  SCAN 0     MATCH hold:* COUNT 1000 -> 81920, []
  SCAN 81920 MATCH hold:* COUNT 1000 -> 12288, [hold:event:17]
  ...
  SCAN 4095  MATCH hold:* COUNT 1000 -> 0,     [hold:event:3]
```

Three rules matter when using `SCAN`:

1. **Empty batches don't mean you're done.** `MATCH` filters *after* Redis reads the
   slice, so a call often returns `[]` even when matches remain later in the table.
   Only `cursor == 0` signals the end.
2. **Duplicates are possible.** If Redis resizes its hash table while you scan, a key
   can be visited twice. `SCAN` guarantees every key present throughout the scan is
   returned *at least once*, so collect results into a `set` if you are counting them.
3. **Tune `COUNT` for the middle ground.** The default (`10`) means 20,000 tiny round
   trips over 200,000 keys; setting `count=200000` turns `SCAN` right back into one
   blocking `KEYS` command. A value around `500`–`1000` keeps each call sub-millisecond
   while finishing in a couple hundred round trips.

In `redis-py`, `r.scan_iter(match=..., count=...)` manages the cursor loop for you and
yields every matched key until the cursor returns to `0`:

```python
matches = set(r.scan_iter(match="cart:*", count=1000))
```

### Spotting blocking commands with `SLOWLOG`

Redis automatically logs any command whose execution time exceeds
`slowlog-log-slower-than` microseconds (10,000 us / 10 ms by default; this lab sets
5,000 us / 5 ms). Running `SLOWLOG GET` shows the exact command, arguments, and
duration. Whenever all clients see a synchronized latency spike at the same moment, the
slow log is the first place to check.

## Common traps

- **Calling `r.scan(0, ...)` once.** A single `SCAN` call only checks one slice and
  often returns an empty list, making your count `0`. Always loop until cursor `0` (or
  use `r.scan_iter`).
- **Setting `count` as large as the keyspace.** `count=200000` forces Redis to scan
  everything in one call, triggering the exact same stall and slow-log entry as `KEYS`.
- **Counting duplicates in a list.** `SCAN` can return the same key more than once; use
  a `set` when deduplicating or counting.

## Try it

Before the run, Redis is seeded with 200,000 keys (`session:*` and `hold:event:*`).
`main.py` currently counts seat holds with `r.keys("hold:*")`, which blocks the server
and trips the 5 ms slow log.

Update `main.py` to count every `hold:*` key without calling `KEYS` and without any
command exceeding 5 ms, keeping the final `{"holds": <count>}` JSON output intact.

### What to look for

The starter's `KEYS` command shows up in the **Slow log** check. Your fixed version
should send a few hundred fast `SCAN` commands, trigger zero slow-log entries, and
report the exact number of seat holds.

