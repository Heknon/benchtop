---
title: Cache or database?
summary: Decide, service by service, what a restart may lose, and which persistence and topology give exactly that.
kind: quiz
minutes: 5
stage: judgment
concepts: [no-persistence, aof-fsync, rdb-snapshots, topology-choice]
assumes: [appendfsync and its price]
sources:
- "target/redis/redis.conf:1414"
- "target/redis/redis.conf:454"
- "target/redis/redis.conf:1473"
- "docs/evidence/memory.py"
quiz:
  questions:
  - id: page-cache
    prompt: |
      gigtix caches rendered event pages in Redis. A miss rebuilds the page
      from the database in about 60 ms. After a restart with an empty cache,
      the database sees about 20 seconds of extra load, which it handles
      without trouble. Which configuration fits this Redis best?
    options:
    - {id: none, label: "No persistence: `save \"\"` and `appendonly no`"}
    - {id: rdb, label: "RDB snapshots, `save 60 1000`, to restart warm"}
    - {id: everysec, label: "AOF with `appendfsync everysec`, the default"}
    - {id: always, label: "AOF with `appendfsync always`, to lose nothing"}
    answer: none
    explanation: "Everything in this Redis can be rebuilt, and the cost of rebuilding was measured as acceptable. Persistence would add forks for snapshots or a file written on every change, to protect data that has a better copy elsewhere. A warm restart with RDB is worth it only when an empty cache would hurt the database; here it doesn't."
  - id: snapshot
    prompt: |
      A Redis runs with `save 300 100` and `appendonly no`. Its last snapshot
      finished at 10:05:00. Between then and 10:07:30 it takes 400 writes;
      at 10:07:30 the process is killed with `kill -9` and restarted. What
      does it hold after the restart?
    options:
    - {id: all, label: "All the data: Redis writes a final snapshot when it is killed"}
    - {id: snap, label: "The data as of 10:05:00; the 400 later writes are lost"}
    - {id: minute, label: "The data as of about 10:07:00: snapshots run every minute"}
    - {id: empty, label: "Nothing: a snapshot is only loaded after a clean shutdown"}
    answer: snap
    explanation: "`save 300 100` means: snapshot when at least 300 seconds have passed and at least 100 keys changed since the last one. At 10:07:30 only 150 seconds had passed, so no new snapshot was taken. `kill -9` gives the process no chance to save; only a clean SHUTDOWN does that. On startup Redis loads `dump.rdb` whatever stopped it, so the data is what that file held at 10:05:00."
  - id: carts
    prompt: |
      Shopping carts live only in Redis. Product says a Redis crash or
      restart must not empty anyone's cart; if the whole machine loses power,
      losing the last second or so of cart changes is acceptable. Which
      setting meets that at the lowest cost?
    options:
    - {id: rdb, label: "RDB snapshots every minute (`save 60 1`)"}
    - {id: everysec, label: "AOF with `appendfsync everysec`"}
    - {id: always, label: "AOF with `appendfsync always`"}
    - {id: replica, label: "No persistence, plus a replica to copy from"}
    answer: everysec
    explanation: "A process crash keeps the operating system's page cache, and Redis has written each command to the AOF before replying, so `everysec` loses nothing on a crash or restart, as the restart lesson showed. A power cut can lose up to about a second (two if the disk stalls), which product accepts. `always` pays an fsync per write for protection nobody asked for; snapshots lose up to a minute even on a crash."
  - id: replica
    prompt: |
      To save disk I/O, a team turns persistence off on the primary and
      relies on its replica for safety. The primary's process crashes and
      its supervisor restarts it within a second, before anything fails
      over. What does the replica hold a few seconds later?
    options:
    - {id: all, label: "Everything: it kept its copy and the primary syncs from it"}
    - {id: lag, label: "Everything except the last moment of replication lag"}
    - {id: empty, label: "Nothing: it resynchronises from the restarted, empty primary"}
    - {id: stale, label: "Its old copy, read-only, until someone promotes it"}
    answer: empty
    explanation: "Measured on this lab: 1,000 keys on the replica before, 1,000 while the primary was down, 0 three seconds after the primary came back. A restarted primary has a new replication ID and no data, so the replica does a full sync and copies the empty dataset. If a primary runs without persistence, it must not be restarted automatically; let Sentinel promote the replica instead, or enable persistence."
  - id: one-write
    prompt: |
      A Redis runs with `appendfsync everysec`. One kind of write, a payment
      record, must be on disk before the confirmation page is shown; the
      other writes on that server may stay with everysec. What gives you
      that?
    options:
    - {id: always, label: "Switch the whole server to `appendfsync always`"}
    - {id: waitaof, label: "`WAITAOF 1 0 <timeout>` after the payment write"}
    - {id: wait, label: "`WAIT 1 <timeout>` after the payment write"}
    - {id: bgsave, label: "`BGSAVE` after the payment write, then read it back"}
    answer: waitaof
    explanation: "`WAITAOF numlocal numreplicas timeout` (Redis 7.2 and later) blocks only the calling client until its earlier writes are fsynced to the local AOF (and to replicas' AOFs if asked); the evidence run returned `[1, 0]`, one local fsync, no replicas asked. `WAIT` confirms replicas received the write, not that anything is on a disk. `BGSAVE` starts a snapshot in the background and returns before it is written; `always` would charge every write for one write's need."
hints:
- For each service, ask first what is lost if Redis comes back empty, and who notices.
- Then match the failure you must survive (a process crash, a machine crash, a restart) with what each setting writes and when.
---

"Is Redis a cache or a database?" has no single answer: it is whichever you configure.
The same server binary can be a disposable cache that restarts empty in milliseconds, or a
store that keeps every acknowledged write through a crash. What decides it is persistence
(nothing, snapshots, an append-only file with one of three fsync policies) and topology
(a replica, Sentinel, a cluster), and each choice costs something: forks, disk writes,
latency on every write, or data on every failure.

Answer for each service what it can afford to lose, then pick the cheapest setup that
loses no more than that. The earlier lessons give you the mechanisms: what `save` rules
do, what the AOF writes before a reply, what each `appendfsync` flushes and when, and
what a restart reads.
