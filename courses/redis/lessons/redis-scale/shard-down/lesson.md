---
title: When a shard goes down
summary: Lose one of three primaries under a running service. Keep serving the other two shards' keys, and pick the dead shard's keys up again once its replica takes over.
kind: code
minutes: 9
stage: failure
concepts: [cluster-failover, full-coverage]
assumes: [Keys and slots]
sources:
- "target/redis/redis.conf:1741"
- "target/redis/redis.conf:1625"
- "target/redis-py/redis/cluster.py#RedisCluster"
- "docs/evidence/cluster.py"
runtime: {timeout: 60}
redis:
  topology: cluster
  events:
  - {op: config, node: node-5, set: {cluster-replica-no-failover: "yes"}, note: "node-5, node-2's replica, takes over only when an operator says so"}
  - {op: kill, node: node-2, at: [2, 3], note: "node-2 (slots 5461-10922) dies"}
  - {op: failover, node: node-5, force: true, at: [8, 9], note: "the operator promotes node-5"}
checks:
- id: killed
  type: events
  title: "The lab killed node-2 while your program ran"
  kind: kill
  count: 1
- id: promoted
  type: events
  title: "node-5 took over node-2's slots"
  kind: promoted
  count: {min: 1}
- id: no-clusterdown
  type: commands
  title: "The other shards never refused a request (no CLUSTERDOWN)"
  err: "^CLUSTERDOWN"
  count: {max: 0}
  pass: "No CLUSTERDOWN replies: node-1 and node-3 kept serving their slots."
  fail: "Healthy nodes answered CLUSTERDOWN: with node-2's slots unserved, the whole cluster stopped accepting queries."
  hint: "That is `cluster-require-full-coverage yes`, the default: a cluster with any slot unserved refuses everything. It is a setting on every node."
- id: node-1
  type: keys
  title: "Every user on node-1's slots was stored (160 of 160)"
  pattern: "user:*"
  node: node-1
  count: 160
- id: node-3
  type: keys
  title: "Every user on node-3's slots was stored (166 of 166)"
  pattern: "user:*"
  node: node-3
  count: 166
- id: resumed
  type: commands
  title: "Writes for node-2's slots resumed on node-5"
  cmd: SET
  node: node-5
  err: none
  count: {min: 20}
  hint: "`RedisCluster` reloads the slot map after a connection error; it needs to keep running (and keep trying new requests) to notice node-5 took over."
- id: no-stall
  type: duration
  title: "Requests for the healthy shards never waited on the dead one (the run took at most 14.5 s)"
  max_s: 14.5
  hint: "500 requests 20 ms apart take about 11 s. A request that blocks while the client retries a dead node holds up every request behind it: redis-py's default retry policy backs off and retries for seconds."
- id: report
  type: report
  title: "Your report's `failed` matches the users missing from Redis"
  compare:
    failed: {keys: "user:*", offset: 500, scale: -1, tolerance: 3}
- id: exit
  type: exit
  title: The program finished without an error
  hint: "Catch errors per request: `redis.exceptions.RedisError` and `RedisClusterException` (which is not a `RedisError`)."
hints:
- "Run the starter and read how it ends. Then look in Commands for which nodes answered what after node-2 died."
- "`rc.config_set('cluster-require-full-coverage', 'no', target_nodes=RedisCluster.ALL_NODES)` changes it on every node."
- "Count a failed request and move on to the next one. A client built with `retry=Retry(NoBackoff(), 0)` fails at once instead of retrying a dead node for seconds."
---

A cluster spreads the keyspace over several primaries so that one machine is not the
whole service. When one primary dies, what should happen is that a third of the requests
fail for a few seconds, until its replica takes over, and the rest carry on. What happens
by default is different.

Each node pings the others over the cluster bus. A node that does not answer for
`cluster-node-timeout` (15 s by default, 2 s in this lab) is flagged as failing, and once a
majority of primaries agree, as `FAIL`. Its replica then asks the other primaries for votes
and promotes itself; the slots are served again.

In between, the dead node's slots have no owner, and `cluster-require-full-coverage`
decides what the *healthy* nodes do:

| `cluster-require-full-coverage` | While some slots are unserved |
|---|---|
| `yes` (the default) | every node answers `CLUSTERDOWN The cluster is down`, for every key |
| `no` | nodes keep serving the slots they own; only the missing slots fail |

`yes` keeps the cluster from serving a partial dataset: a multi-key workflow cannot half
work. `no` keeps two thirds of the service up. For a session store or a cache, partial
service is what you want; for data whose parts only make sense together, maybe not.

The client matters too. redis-py's `RedisCluster` retries a failed command with backoff
and refreshes its slot map between attempts. That rides out short blips, but against a dead
node a single `SET` can block for seconds, and every request behind it waits.

```text
t=2.1  node-2 killed
t=4.5  node-2 FAIL; full coverage yes: node-1 and node-3 answer CLUSTERDOWN
t=8.4  node-5 promoted; all slots served again
```

In this run node-5 is configured not to promote itself (`cluster-replica-no-failover`),
and the lab promotes it with `CLUSTER FAILOVER FORCE` about six seconds after the kill, so
the outage is long enough to see.

### The task

`main.py` stores 500 users, `user:0` to `user:499`, one every 20 ms. Two to three seconds
in, `node-2` (slots 5461-10922) dies; about six seconds later `node-5` takes over. Make the
service survive it:

- keep serving the users whose slots are on `node-1` and `node-3` the whole time;
- count a request that fails and carry on with the next one, without making the
  requests behind it wait;
- once `node-5` has taken over, store `node-2`'s users there again;
- print one JSON line with `ok` and `failed`.

## Common traps

- **No error handling.** The first failed `SET` ends the program, and with it the two
  shards that were fine.
- **Leaving full coverage on.** The shards that were fine refuse requests too, for as long
  as the dead shard has no replacement.

## Try it

Run the starter and read how it ends. Then change the client and the setting, and run it
again.

### What to look for

In **Commands**, `SET`s on `node-1` and `node-3` from start to end with no errors, a gap
on `node-2` after the kill, then `SET`s on `node-5`. `failed` is the users of `node-2`'s
slots that came along during the gap: a few dozen to about a hundred, depending on how
quickly your program moves on.
