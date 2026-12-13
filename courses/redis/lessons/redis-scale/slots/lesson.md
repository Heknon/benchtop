---
title: Keys and slots
summary: Connect to a six-node Redis Cluster with RedisCluster, spread users over three shards, and find out which shard holds each key.
kind: code
minutes: 8
stage: happy
concepts: [hash-slots]
assumes: [One client per process]
sources:
- "target/redis/src/cluster.h#keyHashSlot"
- "target/redis-py/redis/cluster.py#RedisCluster"
- "docs/evidence/cluster.py"
runtime: {timeout: 40}
redis:
  topology: cluster
checks:
- id: users
  type: keys
  title: "1,000 `user:*` keys are stored in the cluster"
  pattern: "user:*"
  count: 1000
- id: node-1
  type: commands
  title: "Writes reached node-1 (slots 0-5460)"
  cmd: SET
  node: node-1
  err: none
  count: {min: 200}
  hint: "A plain `redis.Redis` talks to one node, which answers `MOVED` for the two thirds of the keys it does not own. `redis.cluster.RedisCluster` follows the slot map."
- id: node-2
  type: commands
  title: "Writes reached node-2 (slots 5461-10922)"
  cmd: SET
  node: node-2
  err: none
  count: {min: 200}
- id: node-3
  type: commands
  title: "Writes reached node-3 (slots 10923-16383)"
  cmd: SET
  node: node-3
  err: none
  count: {min: 200}
- id: no-moved
  type: commands
  title: The client routed every write itself (no MOVED replies)
  err: "^MOVED"
  count: {max: 0}
- id: report
  type: report
  title: "Your report gives the slot of `user:42`"
  json: {slot: 15880}
  hint: "`rc.keyslot('user:42')` computes it locally (CRC16 of the key, mod 16384); `CLUSTER KEYSLOT user:42` asks the server."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`from redis.cluster import RedisCluster; rc = RedisCluster.from_url(os.environ['REDIS_CLUSTER_URL'], decode_responses=True)`."
- "Pipelines in a cluster are split per node by redis-py: `p = rc.pipeline(); ...; p.execute()` is fine for single-key commands."
- "Print one JSON line at the end, for example `{\"slot\": 15880, \"per_node\": {...}}`."
---

Replicas add read capacity and copies of your data, but they never split memory or write
throughput: every replica holds the entire dataset and every write still hits one primary's
single command thread. When your dataset outgrows one machine's RAM or your write rate
saturates one CPU core, you shard with **Redis Cluster**.

## How 16,384 hash slots work

Redis Cluster divides the entire keyspace into **16,384 hash slots** (`0` through `16383`).
Every key maps deterministically to one slot using a fast checksum:

```text
slot = CRC16(key) mod 16384
```

Each primary shard owns a subset of those slots. In this six-node cluster, three primaries
split the 16,384 slots evenly (and `node-4` through `node-6` replicate them):

```text
  "user:42" --CRC16 mod 16384--> slot 15880
                                      |
  +----------------+------------------+----------------+
  | node-1         | node-2           | node-3         |
  | 0 .. 5460      | 5461 .. 10922    | 10923 .. 16383 |
  +----------------+------------------+----------------+
                                        ^ owner!
```

Every node knows the complete slot map, but it only stores keys for its own slots. Redis
Cluster does **not** proxy requests between nodes: if a plain client sends `SET user:42` to
`node-1`, `node-1` computes slot `15880`, sees `node-3` owns it, and replies
`MOVED 15880 <host:port>`.

## Routing with RedisCluster

A cluster-aware client avoids those redirects. On startup, `redis.cluster.RedisCluster`
connects to any single seed node, fetches the full slot map with `CLUSTER SHARDS` (or
`CLUSTER SLOTS`), opens a connection pool per node, and computes `CRC16(key) mod 16384`
locally before sending each command straight to the owning primary:

```python
from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)

slot = rc.keyslot("user:42")  # computed locally: 15880
per_node = {
    f"{n.host}:{n.port}": rc.dbsize(target_nodes=n)
    for n in rc.get_primaries()
}
```

Non-transactional pipelines (`rc.pipeline()`) work in a cluster too: `redis-py` groups your
queued commands by owning primary and flushes one batch per node.

| Environment variable | What it is |
|---|---|
| `REDIS_CLUSTER_URL` | address of one seed node in the cluster (any node works) |
| `REDIS_CLUSTER_NODES` | all six nodes, `host:port,...` |

## Common traps

- **Using plain `redis.Redis` against a cluster node.** It talks to that one node only and
  crashes with `MovedError` on the two-thirds of keys owned by other shards.
- **Calling `rc.dbsize()` without specifying a single node.** Passing
  `target_nodes=RedisCluster.PRIMARIES` sums all three primaries together; pass each node
  from `rc.get_primaries()` individually to see how many keys each shard holds.

## Try it

`main.py` tries to write 1,000 keys (`user:0` through `user:999`) through a plain
`redis.Redis` client connected to one cluster node.

1. Run the starter first to see it fail immediately with `MovedError`.
2. Switch to `redis.cluster.RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"],
   decode_responses=True)` and write all 1,000 `user:*` keys (a pipeline makes this fast).
3. Print one JSON line containing `"slot": rc.keyslot("user:42")` (and optionally
   `"per_node"` with each primary's `dbsize`).

### What to look for

In the **Commands** tab, the very first command is `CLUSTER SHARDS` (or `CLUSTER SLOTS`) to
fetch the slot map. After that, the **Node** column shows your `SET` commands spread across
`node-1`, `node-2`, and `node-3`—roughly a third each—with zero `MOVED` replies.
