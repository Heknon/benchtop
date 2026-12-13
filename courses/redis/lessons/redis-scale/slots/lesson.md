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

A Redis Cluster splits the keyspace into **16,384 hash slots**. Each primary owns a range
of slots, and a key's slot is `CRC16(key) mod 16384`. Every node knows the whole slot map,
but stores only its own slots' keys: ask the wrong node and it answers
`MOVED <slot> <host:port>`.

```text
CLUSTER KEYSLOT user:42      -> 15880
GET user:42 (on node-1)      -> MOVED 15880 10.0.0.5:21004    (node-3 owns 10923-16383)
```

A cluster-aware client keeps a copy of the slot map, computes each key's slot and sends
the command straight to its owner. In redis-py that is `redis.cluster.RedisCluster`. It
fetches the map from any node you give it (`CLUSTER SHARDS`), refreshes it on `MOVED`,
and opens one connection pool per node.

| Environment variable | What it is |
|---|---|
| `REDIS_CLUSTER_URL` | one node of this run's cluster (any node works as a start) |
| `REDIS_CLUSTER_NODES` | all six, `host:port,...` |

This run's cluster has three primaries (`node-1` to `node-3`, about 5,461 slots each) and a
replica for each (`node-4` to `node-6`).

### The task

Write 1,000 users (`user:0` to `user:999`, any value) with a cluster client, then print one
JSON line with the slot of `user:42` under the key `slot`. Add how many keys each primary
holds if you like: `rc.dbsize(target_nodes=node)` for each node in `rc.get_primaries()` (with
`target_nodes=RedisCluster.PRIMARIES` redis-py adds the three up).

### What to notice in the results

The **Commands** tab has a Node column: your `SET`s are spread over three nodes, about a
third each, and the client's first command is `CLUSTER SHARDS` (or `CLUSTER SLOTS`), the
map it routes with.
