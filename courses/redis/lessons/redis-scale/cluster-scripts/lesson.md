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

A batch job and a Lua script that have run for years on one Redis meet a cluster:

```text
batch:   CrossSlotTransactionError: All keys involved in a cluster
         transaction must map to the same slot
reserve: Script attempted to access a non local key in a cluster
         node script: c4411f24..., on @user_script:1.
```

Both come from the same rule as **Keeping keys together**: a node can only do something
atomically with keys that are all in one slot, because another slot may be on another
machine. A cluster offers less than one server, and code written for one server assumed
more.

**Pipelines.** A pipeline sends many commands and reads the replies afterwards: one round
trip instead of many. That is all it is. `transaction=True` wraps it in `MULTI`/`EXEC`,
which needs every key in one slot. A plain pipeline (`transaction=False`) works with any
keys: `redis.cluster.ClusterPipeline` groups the commands by the node that owns each key,
sends each node its group in one round trip, and puts the replies back in order. The
groups run independently: if a node fails, its commands fail and the others' do not.

```text
pipe.incrby("views:page-0", 1)   -> node-1
pipe.incrby("views:page-1", 1)   -> node-3      3 nodes, 3 round trips,
pipe.incrby("views:page-2", 1)   -> node-2      not 3,000
```

**Scripts.** `EVAL script numkeys key1 key2 ... arg1 ...` runs a Lua script atomically on
one node. The cluster routes it by the keys you declare (`numkeys` of them), and checks
they share a slot. A script that builds a key name inside Lua (`'orders:' .. sku`) hides it
from that check: on one server it works, in a cluster it works only if the key happens to
live on the same node. Otherwise the script fails at that line, and what it did before that
line stays done: Redis does not roll scripts back.

| Rule | Why |
|---|---|
| pass every key in `KEYS` | the cluster can only route and check what it can see |
| make the keys share a hash tag | so they are in one slot |
| pass everything else in `ARGV` | values are not routed |

### The task

The cluster already holds `stock:{sku-7}` = 40. Make both parts of `main.py` work:

1. The batch applies 3,000 page-view increments to 100 `views:<page>` counters, in as few
   round trips as possible.
2. The reservation script runs 50 times: while there is stock, it takes one and appends the
   order id to the list `orders:{sku-7}`, atomically.

## Common traps

- **`transaction=True` for a batch.** A cluster cannot run one transaction over keys in
  different slots, and the batch did not need one.
- **Keys built inside the script.** They escape the slot check, so the script may work in
  testing (same node by chance) and fail in production.

## Try it

Run the starter, read its two errors, and look at `stock:{sku-7}` in the **Keys** tab:
it already went down, although no order was recorded. Then fix both parts.

### What to look for

In **Commands**, the `INCRBY`s on all three primaries, a handful of round trips each. The
script appears as `EVALSHA <sha> 2 stock:{sku-7} orders:{sku-7}` on `node-3`, 50 times (the
first may be a `NOSCRIPT` followed by a load). 40 return 1, 10 return 0.
