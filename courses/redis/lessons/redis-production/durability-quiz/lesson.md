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
    explanation: "Without persistence, a restarted primary boots with a brand-new replication ID and an empty keyspace. When the replica reconnects, it sees the mismatched replication ID, performs a full resynchronization, and overwrites its entire dataset with the primary's empty state. Auto-restarting a persistence-less primary is a classic production footgun: either enable persistence on the primary or disable auto-restart and let Sentinel promote the replica first."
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
    explanation: "`WAITAOF numlocal numreplicas timeout` (Redis 7.2+) blocks only the calling client until its preceding writes are fsynced to the local AOF (1 local, 0 replicas here), paying the fsync cost only for payments. `WAIT` only confirms that a replica received the write in memory — not that anything hit disk. `BGSAVE` triggers an asynchronous snapshot and returns immediately before it finishes, while `appendfsync always` would penalize every non-payment write on the server."
hints:
- For each service, ask first what is lost if Redis comes back empty, and who notices.
- Then match the failure you must survive (a process crash, a machine crash, a restart) with what each setting writes and when.
---

"Is Redis a cache or a database?" is the wrong question — Redis is whichever durability
contract you configure. The same binary can act as a pure in-memory cache that restarts
empty in milliseconds, or as a durable store that preserves every acknowledged write
across a crash.

Every step up the durability ladder carries an operational price:

- **No persistence** costs zero disk I/O and zero fork pauses, but every restart starts
  from an empty keyspace.
- **RDB snapshots** produce compact point-in-time backups, but fork memory overhead and
  lose any writes since the last completed snapshot.
- **AOF** narrows the loss window dramatically (down to a single write or per-command
  `WAITAOF`), at the cost of continuous disk writes and `fsync` latency.
- **Replication** protects against a dead host, but interacts sharply with persistence
  when a primary restarts.

For each scenario below, work backwards from the failure budget: identify what the
service can afford to lose on a process crash, a power cut, or a restart, then pick the
lightest mechanism that guarantees it.

