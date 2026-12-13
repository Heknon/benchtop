---
title: What survives a restart
summary: The server is killed in the middle of taking orders and started again. Choose the persistence that keeps every order Redis acknowledged, and make the choice outlive the restart too.
kind: code
minutes: 9
stage: failure
concepts: [no-persistence, rdb-snapshots, aof-fsync]
assumes: [Your first keys]
sources:
- "target/redis/redis.conf:454"
- "target/redis/redis.conf:1414"
- "target/redis/redis.conf:1473"
- "target/redis/src/rdb.c#bgsaveCommand"
- "docs/evidence/memory.py"
runtime: {timeout: 40}
redis:
  topology: standalone
  events:
  - {op: kill, node: redis, at: [1.5, 2.5], note: "kill -9: the Redis process dies without warning"}
  - {op: start, node: redis, at: [4.5, 5.5], note: "the server is started again from its data directory and redis.conf"}
checks:
- id: lab
  type: events
  title: The lab killed the server and started it again
  kind: "~^(kill|start)$"
  count: 2
  hint: This check is about the lab. If it fails, the program finished before the server was killed (about 2 s after its first command).
- id: kept
  type: report
  title: Every order Redis acknowledged is still there after the restart
  compare:
    acknowledged: {keys: "order:*", offset: -0.5, tolerance: 0.5}
  fail: Fewer orders are in Redis after the restart than your program had acknowledged before the kill, or the program reported something else.
  hint: "Look at the line your program printed after the restart. What was written to disk before the kill, and what does the server read when it starts?"
- id: survives
  type: config
  title: The persistence you chose is still on after the restart
  key: appendonly
  equals: "yes"
  hint: "The server you see now is the restarted one, and it read its configuration from its redis.conf. CONFIG SET only changes the running process."
- id: truthful
  type: report
  title: "`acknowledged` counts the order writes Redis answered OK"
  compare:
    acknowledged: {commands: {cmd: SET, args: ["~^order:"], err: none}, tolerance: 1}
  hint: Count an order only after the SET returned.
- id: volume
  type: report
  title: Orders were flowing when the server was killed
  json: {acknowledged: {min: 100}}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Snapshots happen when their conditions are met (`save <seconds> <changes>`); count how long the program ran before the kill."
- "An append-only file logs every write as it happens. `appendonly yes` turns it on; `appendfsync` decides how often it is flushed to the disk."
- "`r.config_rewrite()` writes the running configuration back into the server's redis.conf."
---

Gigtix's orders service writes every confirmed order to Redis and shows the customer a
receipt. One evening, the Linux OOM killer terminates the Redis process (`kill -9`). The
process supervisor restarts Redis three seconds later, the app reconnects, and traffic
resumes — except every order from the last hour has vanished.

Redis serves all reads and writes from RAM. What comes back after a crash depends entirely
on what you configured Redis to write to disk — and what its `redis.conf` tells it to load
when it boots back up.

## Three persistence modes: what survives a `kill -9`

```text
time ────────────────────────────────────────────►
writes  * * * * * * * * * * * * * *   X kill -9
none    (nothing on disk)             ─► empty
RDB     [snap]            [snap]      ─► last snapshot
AOF     * * * * * * * * * * * * * *   ─► every logged write
```

- **No persistence** (`save ""`, `appendonly no`): nothing is written to disk, so every
  restart starts empty. Ideal for a pure cache backed by a database.
- **RDB snapshots** (`save 3600 1 300 100 60 10000`): Redis forks a child process to dump
  a point-in-time `dump.rdb` file whenever a rule triggers (for example, at least 60
  seconds elapsed *and* at least 10,000 keys changed). RDB files are compact and fast to
  load, making them great for backups, but a sudden crash loses every write since the last
  completed snapshot.
- **AOF — Append-Only File** (`appendonly yes`): Redis logs every write command to an
  append-only file as it executes and replays that log on startup. Because Redis calls
  `write(2)` to the AOF before sending `+OK` back to the client, every acknowledged write
  is already in the OS page cache when the client hears `OK`. A `kill -9` kills the Redis
  process, not the kernel's page cache, so those writes survive a process crash.

`appendfsync` controls how frequently the kernel flushes the AOF from page cache to
physical disk (`always`, `everysec`, or `no`). The next lesson benchmarks what each
policy costs.

## Why `CONFIG SET` alone is not enough

Changing persistence with `r.config_set(...)` only mutates the running process in memory.
When the supervisor restarts Redis, the new process reads its `redis.conf` from disk. If
`redis.conf` still has `appendonly no`, Redis boots up ignoring the AOF file entirely —
your data is sitting on disk, unread.

```python
r.config_set("appendonly", "yes")
r.config_set("appendfsync", "everysec")
r.config_rewrite()  # persists the running config back into redis.conf
```

> [!WARNING]
> Without `CONFIG REWRITE` (or updating `redis.conf` in your deployment config), enabling
> AOF at runtime gives a false sense of security: the AOF is written while Redis runs,
> then ignored the moment Redis restarts.

## Common traps

- **Relying on RDB `save` rules for recent writes.** If the server crashes before a
  `save <seconds> <changes>` threshold fires, zero writes since the last snapshot are on
  disk.
- **Forgetting `CONFIG REWRITE`.** `CONFIG SET appendonly yes` works only until the crash;
  after restart, `appendonly` reverts to `no` and the restarted instance comes up empty.
- **Counting unacknowledged writes.** Increment `acknowledged` only after `SET` returns
  successfully; a write interrupted mid-flight by `kill -9` may or may not have landed.

## Try it

`main.py` configures persistence, writes `order:*` keys in a loop until the lab kills
Redis with `kill -9` (about 2 seconds after the first command), waits for the supervisor
to restart Redis 3 seconds later, and counts how many orders survived.

1. Run the starter first and see how many acknowledged orders survive under the default
   `save 3600 1 300 100 60 10000` snapshot rule.
2. Replace the `save` configuration with AOF (`appendonly yes` and `appendfsync everysec`),
   and persist the change to `redis.conf` with `r.config_rewrite()`. Leave the order loop
   unchanged.
3. Optional experiment: run once *without* `r.config_rewrite()` to watch the restarted
   server come back with `appendonly=no` and zero orders.

### What to look for

The starter loses all acknowledged orders. With AOF enabled and persisted via
`CONFIG REWRITE`, `after_restart` matches `acknowledged` (or is at most 1 higher if a
write reached the AOF just as the reply was cut off by `kill -9`), and the restarted
server reports `appendonly=yes`.

