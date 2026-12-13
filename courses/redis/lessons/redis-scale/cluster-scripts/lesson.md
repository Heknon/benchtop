---
title: Pipelines and scripts in a cluster
summary: Make a batch job and a Lua script written for one Redis work in a cluster. A pipeline is split per node; a script may touch only the keys it declares, all in one slot.
kind: code
minutes: 8
stage: failure
concepts: [cluster-pipelines, crossslot, lua-scripts]
assumes: [Keeping keys together]
sources:
- "target/redis-py/redis/cluster.py#ClusterPipeline"
- "target/redis/src/cluster.c#getNodeByQuery"
- "docs/evidence/cluster.py"
runtime: {timeout: 40}
redis:
  topology: cluster
  seed:
  - ["SET", "stock:{sku-7}", "40"]
checks:
- id: views
  type: keys
  title: "The batch stored view counts for all 100 pages"
  pattern: "views:*"
  count: 100
  hint: "A pipeline with `transaction=True` is a MULTI/EXEC: in a cluster every key must be in one slot, and 100 pages are not."
- id: page-0
  type: value
  title: "`views:page-0` holds its total (116)"
  key: "views:page-0"
  node: node-1
  equals: 116
- id: trips
  type: round_trips
  title: "The 3,000 increments arrived in at most 30 round trips"
  cmd: INCRBY
  max: 30
  hint: "Send them in one pipeline: redis-py splits it per node and sends each node its share at once."
- id: reserved
  type: commands
  title: "All 50 reservations ran as a script that declares both of its keys"
  cmd: [EVAL, EVALSHA, FCALL]
  args: [null, "2"]
  err: none
  count: {min: 50}
  hint: "Look at the script's second argument (`numkeys`): every key the script reads or writes is passed in KEYS, not built inside the script."
- id: script-errors
  type: commands
  title: "No script failed on the server"
  cmd: [EVAL, EVALSHA, FCALL]
  err: "^(?!NOSCRIPT)."
  count: {max: 0}
  pass: "No script errors (a NOSCRIPT before the first load does not count)."
  hint: "`Script attempted to access a non local key` means the script touched a key that lives on another node."
- id: stock
  type: value
  title: "The stock ran out exactly (`stock:{sku-7}` is 0)"
  key: "stock:{sku-7}"
  node: node-3
  equals: 0
- id: orders
  type: value
  title: "`orders:{sku-7}` lists the 40 orders that got stock"
  key: "orders:{sku-7}"
  node: node-3
  length: 40
  hint: "A script that fails half-way keeps what it already did: the stock went down, the order was never recorded."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Run the starter: it prints one error per part. Read both."
- "`rc.pipeline(transaction=False)` is a plain pipeline; `register_script(...)` returns a callable taking `keys=[...]` and `args=[...]`."
- "In the script, replace the key name written in Lua with `KEYS[2]`, and pass `orders:{sku-7}` as the second key."
---

A nightly analytics batch and an inventory-reservation Lua script have run cleanly for
years on a single Redis server. The day you move to Redis Cluster, both fail with
different errors:

```text
batch:   CrossSlotTransactionError: All keys involved in a
         cluster transaction must map to the same slot
reserve: Script attempted to access a non local key in a
         cluster node script
```

Both failures come from the same rule you saw in **Keeping keys together**: a cluster node
can only execute atomic operations over keys in **one slot**, because any other slot can
live on another machine.

## Cluster pipelines: batching without transactions

A pipeline is a network optimization: instead of waiting for one reply before sending the
next command, you queue commands and flush them together.

Passing `transaction=True` wraps the batch in `MULTI`/`EXEC`, which forces every key in
the batch into a single slot—impossible for 100 unrelated `views:page-*` counters. A
non-transactional pipeline (`transaction=False`) works across any number of slots:
`ClusterPipeline` computes each key's slot, splits the commands into one batch per owning
primary, sends each primary its share in a single round trip, and reassembles the replies
in order:

```text
pipe = rc.pipeline(transaction=False)
  incrby("views:page-0", 1)  ---> node-1  (1 round trip)
  incrby("views:page-1", 1)  ---> node-3  (1 round trip)
  incrby("views:page-2", 1)  ---> node-2  (1 round trip)
```

Instead of 3,000 network round trips, 3,000 increments complete in just a few round trips
total. The trade-off is that each shard executes its batch independently—there is no
cross-shard atomicity if one node fails mid-batch.

## Lua scripts: declare every key in KEYS

`EVAL` / `EVALSHA` runs a Lua script atomically on a single primary. Before sending the
script, the cluster client inspects the `keys` list you pass (`numkeys` in the Redis
protocol), verifies that every declared key hashes to the **same slot**, and routes the
script to the primary that owns that slot.

If your Lua code hardcodes or concatenates a key name inside the script body (such as
`'orders:sku-7'`), the cluster never sees it before routing. On a single Redis server that
works; in a cluster, it crashes mid-execution the moment that undeclared key lives on a
different node:

```python
SCRIPT = """
local left = tonumber(redis.call('GET', KEYS[1]) or '0')
if left <= 0 then return 0 end
redis.call('DECR', KEYS[1])
redis.call('RPUSH', KEYS[2], ARGV[1])
return 1
"""
reserve = rc.register_script(SCRIPT)
reserve(keys=["stock:{sku-7}", "orders:{sku-7}"], args=["order-0"])
```

> [!WARNING]
> **Redis never rolls back Lua scripts.** If a script executes `DECR KEYS[1]` and then
> fails on the next line because `'orders:sku-7'` is on another node, the `DECR` stays
> committed—stock disappears while no order is recorded.

| Rule | Why |
|---|---|
| Pass every key in `KEYS` | Redis and `redis-py` can only route and slot-check keys you declare |
| Give those keys a shared hash tag | Ensures every key in `KEYS` hashes to the same slot |
| Pass values and IDs in `ARGV` | Non-key arguments are not hashed or routed |

## Common traps

- **Using `transaction=True` for a multi-slot batch.** `MULTI`/`EXEC` cannot span slots in
  Redis Cluster, and independent counters do not need a cross-key transaction.
- **Building key names inside Lua.** Undeclared keys bypass routing checks, so a script
  may pass by sheer luck in development (if both slots happen to live on the same shard)
  and corrupt data in production.

## Try it

The cluster is pre-seeded with `stock:{sku-7}` = `40`. `main.py` has two broken parts:

1. Run the starter first, read both errors it prints, and inspect `stock:{sku-7}` in the
   **Keys** tab—notice that stock already dropped even though zero orders were recorded.
2. Fix the nightly batch to use a non-transactional cluster pipeline
   (`rc.pipeline(transaction=False)`) so all 3,000 increments finish in at most 30 round
   trips.
3. Fix the `RESERVE` Lua script so it reads `KEYS[2]` instead of the hardcoded
   `'orders:sku-7'`, and pass `["stock:{sku-7}", "orders:{sku-7}"]` in `keys=...`.
4. Run it again and confirm all 100 `views:*` keys are populated, `stock:{sku-7}` reaches
   `0`, and `orders:{sku-7}` contains all 40 orders.

### What to look for

In the **Commands** tab, `INCRBY` commands run across all three primaries in just a
handful of round trips. The reservation script runs 50 times on `node-3` as
`EVALSHA <sha> 2 stock:{sku-7} orders:{sku-7} ...` (the very first call may return
`NOSCRIPT` while `redis-py` loads the script): 40 return `1`, and the last 10 return `0`.
