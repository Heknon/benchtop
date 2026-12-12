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

`KEYS hold:*` looks harmless in development, where Redis holds a few hundred keys. In
production it walks **every key in the database in one command**, and Redis runs one
command at a time: while KEYS runs, every other client waits. On this lab's evidence run,
`KEYS user:99999*` over a million keys took 175 ms and found 11 keys. A login that
normally takes a millisecond took 175.

### SCAN: a cursor over the keyspace

`SCAN cursor MATCH pattern COUNT n` looks at about `n` slots of the keyspace, returns the
keys among them that match, and a cursor for where to continue. You start at cursor 0
and stop when Redis hands back 0. Each call is short, and other clients' commands run in
between.

```text
SCAN 0     MATCH hold:* COUNT 1000  ->  cursor 81920, []
SCAN 81920 MATCH hold:* COUNT 1000  ->  cursor 12288, [hold:event:17]
...
SCAN 4095  MATCH hold:* COUNT 1000  ->  cursor 0,     [hold:event:3]
```

MATCH filters *after* the keys are read, so a batch can be empty even though matches
remain: in the evidence run, one SCAN call returned 0 of 11 matching keys. The cursor,
not the batch, says when you are done. redis-py's `scan_iter(match=..., count=...)` keeps
calling SCAN until the cursor is 0.

SCAN guarantees that a key present for the whole scan is returned at least once; a key
can be returned twice, so collect into a set if you count. `COUNT` trades round trips
for the length of each call: 10 (the default) means 20,000 round trips here.

### Seeing it: SLOWLOG

Redis records every command that ran longer than `slowlog-log-slower-than` microseconds
(10,000 by default; this lesson sets 5,000) in the **slow log**. `SLOWLOG GET` shows each
entry with its duration and arguments. It is the first place to look when every client
sees the same latency spike.

## Common traps

- **One SCAN call.** It returns a slice, often nothing, and the report says 0.
- **COUNT as large as the keyspace.** `count=200000` is KEYS again: one long command.
- **Counting duplicates.** SCAN may return a key twice.

## Try it

Redis holds 200,000 keys before the run, among them some seat holds named
`hold:event:<n>`. Change `main.py` to count them without KEYS and without any command
from your program taking more than 5 ms. Print `{"holds": <count>}` on the last line.

### What to look for

The starter's KEYS shows up in the slow log. Your version sends SCAN a few hundred
times, none of them slow, and reports the same number of holds as the checker counts.
