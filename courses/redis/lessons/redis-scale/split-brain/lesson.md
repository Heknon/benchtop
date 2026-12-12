---
title: Split brain
summary: Cut the primary off from its replicas and Sentinels while your writer still reaches it. Stop it from accepting writes that the failover will throw away.
kind: code
minutes: 10
stage: failure
concepts: [split-brain, min-replicas, wait-command, async-replication]
assumes: [Surviving a failover]
sources:
- "target/redis/redis.conf:823"
- "target/redis/src/sentinel.c#sentinelFailoverSelectSlave"
- "docs/evidence/replication.py"
runtime: {timeout: 60}
redis:
  topology: sentinel
  sentinel: {down_after_ms: 1500, failover_timeout_ms: 6000}
  settle_s: 9
  events:
  - {op: isolate, node: primary, at: [1, 1.5], note: "the primary loses its replicas and Sentinels; your program still reaches it"}
  - {op: heal, node: primary, at: [5.5, 6], note: "the partition heals"}
checks:
- id: isolated
  type: events
  title: The lab cut the primary off from its replicas and Sentinels
  kind: isolate
  count: 1
- id: promoted
  type: events
  title: Sentinel promoted a replica
  kind: promoted
  count: {min: 1}
- id: refused
  type: commands
  title: The cut-off primary refused writes instead of accepting them
  cmd: SET
  node: primary
  err: "^NOREPLICAS"
  count: {min: 1}
  pass: "The old primary answered NOREPLICAS instead of accepting writes it could not replicate."
  fail: "No write to `primary` was refused: cut off from its replicas, it accepted every write it received."
  hint: "Nothing tells the old primary it has been replaced: it accepts every write it gets. `min-replicas-to-write` makes it refuse writes when no replica is attached."
- id: everywhere
  type: config
  title: "Every server refuses writes when it has no replica (`min-replicas-to-write` at least 1)"
  key: min-replicas-to-write
  equals: "~^[1-9]"
  hint: "The setting is per server, and any replica may be the primary after the failover. `CONFIG SET` it on the primary and on both replicas."
- id: resumed
  type: commands
  title: Your writes resumed on the new primary
  cmd: SET
  node: "~^replica-"
  err: none
  count: {min: 100}
  hint: "A connection that is still open to the old primary keeps being used. When it answers `NOREPLICAS`, disconnect the pool (`r.connection_pool.disconnect()`) so the next attempt asks Sentinel again."
- id: acked
  type: report
  title: "Every write you counted as acknowledged survived the partition"
  compare:
    acked: {keys: "booking:*", tolerance: 2}
  hint: "Writes the old primary accepted during the partition are erased when it rejoins as a replica of the new primary. Count a write only when `SET` returned."
- id: retried
  type: report
  title: "No booking was dropped (your report says `failed: 0`)"
  json: {failed: 0}
  hint: "`NOREPLICAS` refuses this write on this server; it does not lose the booking. Retry the same key, through Sentinel, until the new primary takes it, and count as `failed` only the bookings you gave up on."
- id: exit
  type: exit
  title: The program finished without an error
  hint: "`NOREPLICAS` arrives as a plain `redis.ResponseError`: catch it, check the message, and retry the same key."
hints:
- "Run the starter and compare `acked` with the number of `booking:*` keys: that gap is the writes the old primary accepted while it was cut off."
- "`min-replicas-to-write 1` with a small `min-replicas-max-lag` (a couple of seconds) on every server, set with `CONFIG SET` at the start of the program."
- "Treat `NOREPLICAS` like a connection error: drop the pool's connections, wait, retry the same key for a few seconds."
---

**Surviving a failover** handled a primary that died. A primary that is *cut off* is worse.
Picture a network partition: the primary can no longer reach its replicas or the
Sentinels, but your application servers, on its side of the partition, still reach it.

```text
        app ------- primary      |      replica-1   replica-2
                                 |      sentinel-1..3
         partition  ------------ + ------------------------
```

The Sentinels stop hearing from the primary, agree it is down after
`down-after-milliseconds` (1.5 s here) and promote a replica. Now there are two primaries.
Nobody tells the old one: your writer's connection to it is still open, so it keeps
writing there, and every write returns `OK`. When the partition heals, Sentinel turns the
old primary into a replica of the new one, and a replica that resyncs throws its own data
away. Every write it accepted during the partition is gone, although each was
acknowledged.

```text
14:02:11  isolate   old primary keeps answering OK      (writes 52..310)
14:02:13  Sentinel  promotes replica-1                   (two primaries)
14:02:16  heal      old primary rejoins as a replica of replica-1
14:02:27            old primary resyncs: writes 52..310 are erased
```

Asynchronous replication cannot prevent this, but the old primary can refuse to take part
in it. With

```text
min-replicas-to-write 1
min-replicas-max-lag 2
```

a primary refuses writes unless at least one replica is attached and has acknowledged
within the last 2 s. Cut off from its replicas, it answers
`NOREPLICAS Not enough good replicas to write`. The client must then go back to Sentinel:
the old connection still works, it just refuses. After the failover, Sentinel names the new
primary.

The price is availability: with its only replicas gone, a primary that is perfectly healthy
refuses writes too. With two replicas you could require one and tolerate losing the other.
`WAIT` (the previous module) tells *one client* whether its write reached a replica; it does
not stop the old primary from accepting writes from everyone else.

### The task

`main.py` is the writer from **Surviving a failover**: Sentinel, retries, an `acked`
count. A second into the run the lab cuts the primary off from its replicas and Sentinels
(but not from your program), and heals the partition about 4.5 s later. Make sure every
write you count as acknowledged is still there afterwards:

- set `min-replicas-to-write` (and a small `min-replicas-max-lag`) on **every** server at
  the start of the program (`REDIS_URL` and `REDIS_REPLICA_URLS` reach each one directly);
- when a write is refused with `NOREPLICAS`, drop the client's connections and retry the
  same key, so the retry goes to whoever Sentinel names;
- print one JSON line with `acked` and `failed` (the bookings you gave up on).

The checks run about 9 s after your program ends, once Sentinel has turned the old primary
into a replica.

## Common traps

- **Setting it on the primary only.** After the failover a replica is the primary, without
  the setting.
- **Retrying `NOREPLICAS` on the same connection.** It goes to the same cut-off primary until
  the retry gives up.

## Try it

Run the starter first. Its `acked` is several hundred higher than the number of
`booking:*` keys in the **Keys** tab. Then add the setting and the handling.

### What to look for

In **Commands**, filtered on node `primary`: a few `SET`s answered `NOREPLICAS` right after
the partition starts, then nothing on `primary` until the end. The writes continue on the
promoted replica. `acked` and the key count are equal.
