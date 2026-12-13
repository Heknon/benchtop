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
  - {op: failover, node: node-5, force: true, at: [6, 7], note: "the operator promotes node-5"}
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
  title: "Requests for the healthy shards never waited on the dead one (the run took at most 13 s)"
  max_s: 13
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

You sharded your service across three Redis Cluster primaries so one machine would not be
a single point of failure. Then `node-2` (slots `5461–10922`) crashes. You expect one
third of your traffic to fail briefly until `node-2`'s replica takes over, while `node-1`
and `node-3` keep serving the other two thirds. By default, **100% of your service goes
dark instead**.

## How a cluster detects and handles a dead primary

Cluster nodes continuously ping one another over the cluster bus. When `node-2` goes
silent for `cluster-node-timeout` (15 s by default, 2 s in this lab), peers flag it as
probably failing (`PFAIL`), and once a majority of primaries agree, as `FAIL`. Its replica
(`node-5`) then requests votes from the other primaries and promotes itself.

In the gap while `node-2`'s slots have no owner, `cluster-require-full-coverage` controls
how the **healthy** shards behave:

| `cluster-require-full-coverage` | While any slot has no primary |
|---|---|
| `yes` (default) | every node rejects **all** queries with `CLUSTERDOWN The cluster is down` |
| `no` | healthy nodes keep serving their own slots; only the dead shard's slots fail |

```text
t=2.1s  node-2 killed (slots 5461..10922 unserved)
t=4.5s  node-2 marked FAIL
        full-coverage yes -> node-1 & node-3: CLUSTERDOWN
        full-coverage no  -> node-1 & node-3 keep serving
t=6.4s  node-5 promoted; all 16,384 slots served again
```

`yes` protects applications that cannot tolerate partial datasets. For session stores,
caches, or independent user records, `no` is usually what you want: keeping two thirds of
your users online beats a total outage.

> [!NOTE]
> In this lab, `node-5` starts with `cluster-replica-no-failover yes` so it does not
> promote itself immediately; the lab runs `CLUSTER FAILOVER FORCE` ~4 seconds after the
> kill so you can observe the partial outage clearly.

## Failing fast so healthy shards do not stall

Server configuration is only half the fix. By default, `redis-py`'s `RedisCluster` retries
a failed command with backoff while attempting to reconnect. Against a dead node, a single
`SET` can block for seconds—stalling every healthy `node-1` and `node-3` request waiting
behind it.

Configure a fail-fast client with short timeouts and zero retries, disable full coverage
on **every** node, and catch per-request errors so the loop moves straight on to the next
user:

```python
from redis.backoff import NoBackoff
from redis.cluster import RedisCluster
from redis.exceptions import RedisClusterException, RedisError
from redis.retry import Retry

rc = RedisCluster.from_url(
    os.environ["REDIS_CLUSTER_URL"],
    decode_responses=True,
    socket_timeout=0.5,
    socket_connect_timeout=0.5,
    retry=Retry(NoBackoff(), 0),
)
rc.config_set("cluster-require-full-coverage", "no", target_nodes=RedisCluster.ALL_NODES)
```

Even with `Retry(NoBackoff(), 0)`, `RedisCluster` still refreshes its slot map after a
connection failure—so as soon as `node-5` is promoted, subsequent requests for slots
`5461–10922` automatically route to `node-5` and succeed again.

## Common traps

- **Leaving `cluster-require-full-coverage` at `yes` (or setting it on one node only).**
  Every healthy node checks its own setting; pass `target_nodes=RedisCluster.ALL_NODES` so
  both `node-1` and `node-3` stay open.
- **Keeping default client retries.** Retrying a dead shard with backoff holds up the
  entire loop and pushes the run past the 13-second budget.
- **Catching only `RedisError`.** In `redis-py`, `RedisClusterException` does **not**
  inherit from `RedisError`; catch `(RedisError, RedisClusterException)`.

## Try it

`main.py` stores 500 users (`user:0` through `user:499`), one every 20 ms (~10–11 seconds
total). Between 2 and 3 seconds in, `node-2` dies; around 6 to 7 seconds in, `node-5`
takes over its slots.

1. Run the starter first to see how an unhandled failure on `node-2` kills the entire
   program.
2. Build `rc` with short timeouts (`0.5` s) and `retry=Retry(NoBackoff(), 0)`, and call
   `rc.config_set("cluster-require-full-coverage", "no",
   target_nodes=RedisCluster.ALL_NODES)`.
3. Wrap `rc.set(f"user:{i}", "active")` in `try / except (RedisError,
   RedisClusterException):` to increment `failed` and continue immediately to the next
   user.
4. Keep the final JSON line reporting `ok` and `failed`.

### What to look for

In the **Commands** tab, `SET` commands on `node-1` and `node-3` run from start to finish
with zero `CLUSTERDOWN` errors. You will see a gap on `node-2` after the kill, followed by
`SET` commands resuming on `node-5` once it is promoted. `failed` matches the users from
`node-2`'s slots that arrived during that gap, and the whole run finishes in under 13 s.
