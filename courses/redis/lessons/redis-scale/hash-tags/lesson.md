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

On a single Redis, a cart update is one transaction:

```python
tx = r.pipeline(transaction=True)      # MULTI
tx.hincrby("cart:42:items", "sku-7", 1)
tx.incrby("cart:42:total", 30)
tx.execute()                           # EXEC: both or neither
```

Run the same code against a cluster and it fails before anything is sent:

```text
CrossSlotTransactionError: All keys involved in a cluster transaction
must map to the same slot
```

A cluster node can only run a multi-key command, a transaction or a script when every key
is in **one slot**, because the slot is the unit the cluster moves between nodes: two
slots may live on two machines. The server answers `CROSSSLOT Keys in request don't hash
to the same slot`; redis-py checks first and raises on the client.

`cart:42:items` and `cart:42:total` hash to different slots (the whole key is hashed). A
**hash tag** changes what is hashed: if a key contains `{...}` with something between the
braces, only that part goes into `CRC16(...) mod 16384`.

```text
CLUSTER KEYSLOT cart:42:items        -> 6635
CLUSTER KEYSLOT cart:42:total        -> 11155
CLUSTER KEYSLOT {user:1}:cart        -> 10778
CLUSTER KEYSLOT {user:1}:profile     -> 10778
CLUSTER KEYSLOT {}x                  -> 10595   (empty braces: the whole key)
```

Only the first `{`, and the first `}` after it, count. Whatever you put in the tag decides
where the keys live, so it decides two things at once: which keys are kept together, and
how evenly the keys spread over the shards.

### The task

`main.py` updates 300 carts, one transaction each: add an item to the cart's hash, add the
price to its total, set a one-hour TTL on both. Change `cart_keys` so that each cart's
transaction runs in the cluster and the carts still spread over the three shards. Keep
`items` and `total` in the key names.

## Common traps

- **One tag for everything** (`{cart}:42:items`). Every transaction works, and every cart
  is on one node: that shard does all the work and holds all the memory.
- **Empty braces** (`cart:{}:42:items`). `{}` is not a tag: the whole key is hashed, and the
  two keys are in different slots again.

## Try it

Run the starter and read the error it prints. Then change the two key names and run it
again.

### What to look for

In **Commands**, each cart is `MULTI`, `HINCRBY`, `INCRBY`, `EXPIRE`, `EXPIRE`, `EXEC` on a
single node, and the Node column shows all three primaries, about a hundred carts each.
