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

The orders service writes every confirmed order to Redis and shows the customer a
confirmation page. One evening the Redis process is killed (the kernel's OOM killer, a
`kill -9` by mistake, a crashed host agent) and restarted a few seconds later by its
supervisor. The service reconnects and carries on. The orders from the last hour are gone.

Redis keeps the dataset in memory. What is on disk, and so what a restart brings back,
depends entirely on how the server is configured, and the default configuration of this
lab, like many caches, writes nothing.

### Three answers to "what is on disk?"

```text
time ------------------------------------------->
writes  * * * * * * * * * * * * * * * *   X kill
none    (nothing on disk)                 -> empty
RDB     [snapshot]        [snapshot]      -> up to the
                                             last snapshot
AOF     * * * * * * * * * * * * * * * *   -> every
                                             logged write
```

- **No persistence** (`save ""`, `appendonly no`): a restart is an empty server. Right
  for a pure cache that can be rebuilt from the database.
- **RDB snapshots** (`save 3600 1 300 100 60 10000`, Redis's own default when no
  configuration file sets it): a forked child writes the whole dataset to `dump.rdb` when
  one of the conditions holds: here after 3,600 s and 1 change, 300 s and 100 changes, or
  60 s and 10,000 changes. A crash loses every write since the last snapshot finished.
  Compact, fast to load, good for backups.
- **AOF**, the append-only file (`appendonly yes`): every write command is appended to a
  log as it is executed, and replayed at startup. `appendfsync` controls when the log is
  forced to the disk: `always` (on every write), `everysec` (the default: once a second, in
  the background) or `no` (when the OS decides). The next lesson measures what each costs.

Redis writes the AOF before it sends replies, so a write is in the OS's page cache by the
time the client hears OK. A process crash (`kill -9`, a segfault) doesn't lose the page
cache; only a crash of the machine or its OS loses what was not yet fsynced.

### The configuration has to survive too

`CONFIG SET` changes the running process and nothing else. When the server restarts it
reads its `redis.conf` again, and a setting that lived only in memory is gone, so the new
process starts without the persistence you turned on, and without the data it would have
loaded. `CONFIG REWRITE` writes the running configuration back into the file the server
was started from. In production that file is usually managed by your deployment instead;
either way, the restart must see the setting.

### The task

`main.py` configures the server, then writes orders until the server goes away: about
2 seconds after its first command the lab kills Redis with `kill -9`, and starts it again
3 seconds later from the same data directory and `redis.conf`. The program waits for the
server, counts the orders it finds and prints `acknowledged` and `after_restart`.

Change the persistence settings so that every acknowledged order is there after the
restart. Leave the order loop as it is.

## Common traps

- **Trusting snapshots for recent writes.** A `save` rule that hasn't fired yet protects
  nothing written since the last snapshot.
- **Setting it only at runtime.** `CONFIG SET appendonly yes` works until the restart;
  then the server comes back with `appendonly no` and doesn't even look at the AOF.

## Try it

Run the starter and compare the two numbers it prints. Then change the settings and run
again; try once without `CONFIG REWRITE` to see the second trap for yourself.

### What to look for

The starter loses every order. A correct run ends with `after_restart` equal to
`acknowledged` (or one more, if the server ran a write whose reply never left before the
kill), and `appendonly` still `yes` on the restarted server.
