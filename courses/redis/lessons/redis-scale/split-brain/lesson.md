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

In **Surviving a failover**, the primary crashed cleanly—your socket broke immediately. A
**network partition** is far more dangerous: the primary stays alive and reachable by your
application servers, but is cut off from its replicas and Sentinels.

## How split brain erases acknowledged writes

```text
   app ------ primary   |   replica-1   replica-2
                        |   sentinel-1..3
      partition --------+--------------------------
```

On the right side of the partition, the Sentinels stop hearing from the primary. After
`down-after-milliseconds` (1.5 s here), they reach quorum and promote `replica-1`. Now
there are **two primaries** at once.

On the left side, nothing notifies the old primary that it has been replaced. Your writer's
TCP socket to it is still open and healthy, so every `SET booking:<i>` keeps returning
`OK`. When the partition heals, Sentinel reconfigures the old primary as a replica of
`replica-1`. A replica resyncing from a new primary **throws away its own dataset**—silently
erasing hundreds of bookings your service already acknowledged:

```text
t=1.2s  isolate  old primary replies OK   (writes 52..310)
t=2.8s  Sentinel promotes replica-1       (two primaries!)
t=5.8s  heal     old primary demoted to replica
t=14s   resync   old primary wipes writes 52..310
```

## Stopping an isolated primary with min-replicas

Replicas send `REPLCONF ACK <offset>` heartbeats to their primary every second. You can
tell every Redis server to refuse writes unless it has heard from enough healthy replicas
recently:

```text
min-replicas-to-write 1
min-replicas-max-lag  2
```

With these two settings, a primary checks its replica heartbeats before every write. Once
it has been cut off for 2 seconds, no replica has acknowledged within `min-replicas-max-lag`,
so it refuses every write with:

```text
NOREPLICAS Not enough good replicas to write.
```

That trades availability for safety: if all replicas genuinely die, a healthy primary also
stops accepting writes. With two replicas and `min-replicas-to-write 1`, you can lose one
replica and keep writing, while an isolated primary stops accepting doomed writes within
2 seconds.

Two details make this work in practice:

1. **Configure every server, not just today's primary.** Any replica may be promoted to
   primary next, and `min-replicas-*` is a per-node setting. Use `CONFIG SET` on both
   `REDIS_URL` and every URL in `REDIS_REPLICA_URLS`.
2. **Disconnect the pool on `NOREPLICAS`.** Unlike a crash, `NOREPLICAS` arrives over a
   healthy socket as a `redis.ResponseError`. If you simply retry `r.set(...)`, the pool
   reuses the same open socket to the isolated old primary until your retry loop times out.
   Calling `r.connection_pool.disconnect()` tears down the stale socket so the next retry
   asks Sentinel for the new primary:

```python
except redis.ResponseError as e:
    if not str(e).startswith("NOREPLICAS"):
        raise
    r.connection_pool.disconnect()  # force Sentinel rediscovery
```

> [!NOTE]
> `WAIT` (from **WAIT and what it promises**) only informs *one* client after a write.
> `min-replicas-to-write` protects the entire server by refusing writes from *every*
> client once the primary is cut off from its replicas.

## Common traps

- **Setting `min-replicas-to-write` on `REDIS_URL` only.** After failover, the promoted
  replica becomes the primary without the guardrail.
- **Retrying `NOREPLICAS` without disconnecting the pool.** The TCP connection to the old
  primary is still alive, so retries keep hitting the same isolated node.
- **Forgetting that `NOREPLICAS` is a `redis.ResponseError`.** Catching only
  `ConnectionError`, `TimeoutError`, and `ReadOnlyError` lets `NOREPLICAS` crash the
  writer.

## Try it

`main.py` starts with the Sentinel retry writer from **Surviving a failover**, writing
`booking:0`, `booking:1`, ... every 20 ms for 12 seconds. About 1 second in, the lab
isolates `primary` from its replicas and Sentinels (while your program still reaches it),
then heals the partition around 5.5 seconds in. Checks run ~9 seconds after your program
exits, once Sentinel has demoted the old primary.

1. Run the starter first and compare `acked` in its output against the `booking:*` count in
   the **Keys** tab—hundreds of acknowledged bookings vanished.
2. At the top of `main.py`, connect to `REDIS_URL` and each comma-separated URL in
   `REDIS_REPLICA_URLS`, and `config_set` both `min-replicas-to-write` (at least `1`) and
   `min-replicas-max-lag` (e.g. `2`) on every node.
3. In `write()`, catch `redis.ResponseError`; if the message starts with `"NOREPLICAS"`,
   call `r.connection_pool.disconnect()`, sleep briefly, and retry the same key until the
   deadline.
4. Keep the final JSON line reporting `acked` and `failed`.

### What to look for

In the **Commands** tab, filter on node `primary`: shortly after the partition begins, a
few `SET` commands return `NOREPLICAS`, and then traffic to `primary` stops completely.
Writes resume on the promoted `replica-*` node, `failed` is `0`, and `acked` matches the
number of `booking:*` keys in Redis.
