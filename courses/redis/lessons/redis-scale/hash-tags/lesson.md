---
title: Keeping keys together
summary: Put a cart's two keys in one slot with a hash tag, so its transaction runs in the cluster, without sending every cart to one shard.
kind: code
minutes: 9
stage: failure
concepts: [hash-tags, crossslot, hash-slots]
assumes: [Keys and slots]
sources:
- "target/redis/src/cluster.c#getNodeByQuery"
- "target/redis/src/cluster.h#keyHashSlot"
- "target/redis-py/redis/cluster.py#ClusterPipeline"
- "docs/evidence/cluster.py"
runtime: {timeout: 40}
redis:
  topology: cluster
checks:
- id: exec
  type: commands
  title: "All 300 cart transactions ran (EXEC succeeded)"
  cmd: EXEC
  err: none
  count: 300
  hint: "redis-py refuses a cluster transaction whose keys are in different slots before sending anything (`CrossSlotTransactionError`). Only the hashed part of the key decides the slot."
- id: items
  type: keys
  title: "300 cart item hashes are stored"
  pattern: "*items*"
  count: 300
- id: totals
  type: keys
  title: "300 cart totals are stored"
  pattern: "*total*"
  count: 300
- id: node-1
  type: commands
  title: "Carts are spread: node-1 ran at least 50 of the transactions"
  cmd: EXEC
  node: node-1
  err: none
  count: {min: 50}
  hint: "Each primary owns a third of the slots. Carts whose tags differ land on all three; carts that share one tag land on one."
- id: node-2
  type: commands
  title: "Carts are spread: node-2 ran at least 50 of the transactions"
  cmd: EXEC
  node: node-2
  err: none
  count: {min: 50}
- id: node-3
  type: commands
  title: "Carts are spread: node-3 ran at least 50 of the transactions"
  cmd: EXEC
  node: node-3
  err: none
  count: {min: 50}
- id: no-crossslot
  type: commands
  title: "No command was refused with CROSSSLOT"
  err: "^CROSSSLOT"
  count: {max: 0}
  pass: "No CROSSSLOT replies."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`CLUSTER KEYSLOT cart:42:items` and `CLUSTER KEYSLOT cart:42:total` give two different slots: the whole key is hashed."
- "With braces in the key, only the text between the first `{` and the next `}` is hashed, if it is not empty."
- "Put the part that identifies the cart, and only that, in braces, in both keys."
---

On a single Redis server, updating a shopping cart is a clean atomic transaction:

```python
tx = r.pipeline(transaction=True)      # MULTI
tx.hincrby("cart:42:items", "sku-7", 1)
tx.incrby("cart:42:total", 30)
tx.execute()                           # EXEC: both or neither
```

Point that same code at a Redis Cluster and it fails before a single packet leaves Python:

```text
CrossSlotTransactionError: All keys involved in a cluster
transaction must map to the same slot
```

## Why multi-key operations need one slot

In Redis Cluster, the **hash slot** is the unit of data movement: any two different slots
may live on two different machines today, or be separated during a future reshard. Because
Redis nodes never coordinate distributed locks or two-phase commits across machines, every
atomic multi-key operation—`MGET`, `SUNION`, `MULTI`/`EXEC` transactions, and Lua
scripts—requires **all participating keys to map to the exact same slot**.

If you bypass client checks and send a multi-slot command to a server, Redis rejects it
with `CROSSSLOT Keys in request don't hash to the same slot`. For transactions, `redis-py`
catches this locally and raises `CrossSlotTransactionError`.

## Co-locating keys with hash tags

By default, Redis hashes the entire key string (`CRC16(key) mod 16384`), so
`cart:42:items` and `cart:42:total` land in different slots. A **hash tag** overrides what
gets hashed: if a key contains `{...}` with at least one character between the first `{`
and the first `}` after it, Redis hashes **only the substring inside the braces**:

```text
key                   hashed part       slot
--------------------  ----------------  -----
cart:42:items         cart:42:items      6635
cart:42:total         cart:42:total     11155  (different!)
cart:{user:42}:items  user:42            3359
cart:{user:42}:total  user:42            3359  (same slot!)
cart:{}:42:items      cart:{}:42:items  11181  ({} ignored)
```

You can verify that two keys share a slot right in Python using `rc.keyslot(key)`:

```python
assert rc.keyslot("cart:{user:42}:items") == rc.keyslot("cart:{user:42}:total")
```

> [!WARNING]
> **Watch out for hot shards.** Whatever you put inside `{...}` determines how evenly your
> data spreads across the cluster. Putting a constant prefix in braces—like
> `{cart}:42:items`—makes every single cart hash to the same slot on one primary, turning
> your three-shard cluster into a one-shard bottleneck. Always tag the high-cardinality
> entity ID (`{user:42}` or `{42}`), never a shared prefix.

## Common traps

- **Using one global tag (`{cart}:42:items`).** Every transaction succeeds, but all 300
  carts land on a single primary while the other two primaries sit empty.
- **Empty braces (`cart:{}:42:items`).** Redis ignores `{}` when nothing is between the
  braces and falls back to hashing the whole key, triggering `CROSSSLOT` again.
- **Tagging different substrings on the two keys.** Both keys of a cart must have the
  exact same text inside their first `{...}` pair.

## Try it

`main.py` runs 300 cart updates (`user` 1 through 300). Each update runs a `MULTI`/`EXEC`
transaction that increments an item in the cart's hash, adds the price to its total, and
sets a one-hour TTL on both keys.

1. Run the starter first and read the `CrossSlotTransactionError` it prints.
2. Update `cart_keys(user)` in `main.py` to add a per-cart hash tag so a user's `items`
   and `total` keys share a slot, while different users spread across all three shards.
   Keep `items` and `total` in the key names.
3. Run it again and check that both slots in the JSON output match and `failed` is `0`.

### What to look for

In the **Commands** tab, every cart update appears as `MULTI`, `HINCRBY`, `INCRBY`,
`EXPIRE`, `EXPIRE`, `EXEC` on a single node, with zero `CROSSSLOT` errors. Look at the
**Node** column: all three primaries (`node-1`, `node-2`, `node-3`) should handle roughly
100 carts each.
