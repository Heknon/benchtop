---
title: Redirects during a migration
summary: Keep a reader working while the cluster moves its slot to another node, and account for every ASK and MOVED it was sent.
kind: code
minutes: 8
stage: failure
concepts: [moved-ask]
assumes: [Keys and slots]
sources:
- "target/redis/src/cluster.c#clusterRedirectClient"
- "target/redis-py/redis/cluster.py#NodesManager"
- "docs/evidence/cluster.py"
runtime: {timeout: 40}
redis:
  topology: cluster
  seed:
  # item:{hot}:0 .. item:{hot}:199 (\x7b is "{", doubled for the generator's str.format)
  - {gen: strings, pattern: "item:\x7b\x7bhot}}:{i}", value: "stock {i}", count: 200}
  events:
  - {op: migrate_begin, slot: 6093, at: [1, 1.5], note: "slot 6093 starts moving from node-2 to node-1"}
  - {op: migrate_keys, slot: 6093, count: 100, at: [2.5, 3], note: "100 of its 200 keys are moved"}
  - {op: migrate_end, slot: 6093, at: [4.5, 5], note: "the rest are moved; node-1 owns slot 6093"}
checks:
- id: migrated
  type: events
  title: "The lab moved slot 6093 while your program ran"
  kind: migrate_end
  count: 1
- id: no-errors
  type: report
  title: "Every read returned its item (your report says `errors: 0`)"
  json: {errors: 0}
  hint: "During the migration, the keys already moved are on node-1, which serves them only to a client that says `ASKING` first."
- id: reads
  type: report
  title: "Your `reads` matches the GETs that succeeded"
  compare:
    reads: {commands: {cmd: GET, err: none}, tolerance: 0}
- id: asking
  type: commands
  title: "Your program followed ASK redirects (ASKING on the importing node)"
  cmd: ASKING
  node: node-1
  count: {min: 1}
- id: ask
  type: report
  title: "Your report counts the ASK replies the cluster sent"
  compare:
    ask: {commands: {err: "^ASK "}, tolerance: 0}
  hint: "Count them as they happen, or ask the nodes: `INFO errorstats` on each primary has `errorstat_ASK` and `errorstat_MOVED`."
- id: moved
  type: report
  title: "Your report counts the MOVED replies the cluster sent"
  compare:
    moved: {commands: {err: "^MOVED "}, tolerance: 0}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "ASK means: this one key is over there right now, ask that node, but keep your map. MOVED means: this slot lives over there from now on, update your map."
- "To follow an ASK by hand, send `ASKING` and then the command on the same connection to the node in the reply (a two-command pipeline does that). Or use `RedisCluster`, which does it for you."
- "`AskError` and `MovedError` carry `host` and `port`; `MovedError` is a subclass of `AskError`, so catch it first."
---

A cluster is resharded while it serves traffic: an operator adds a node, or moves slots off
a busy one. The unit that moves is the slot, and moving a slot takes time, key by key. For
a while, some of its keys are on the old node and some on the new one. Every client that
reads those keys has to cope.

The two nodes tell clients where to go, with two different replies:

```text
migrating (node-2)              importing (node-1)
GET item:{hot}:17 -> "stock 17" (still here)
GET item:{hot}:42 -> ASK 6093 10.0.0.5:21000
                                ASKING
                                GET item:{hot}:42 -> "stock 42"
... migration ends: node-1 owns slot 6093
GET item:{hot}:9  -> MOVED 6093 10.0.0.5:21000
                                GET item:{hot}:9  -> "stock 9"
```

- **ASK** comes from the node the slot is leaving, for a key it no longer has. It means
  "for this one request, try the other node". The client sends `ASKING` and then the
  command to that node, which would otherwise answer `MOVED` back, since it does not own
  the slot yet. The client does **not** update its slot map: the next key of that slot may
  still be on the old node.
- **MOVED** means the slot belongs to another node now. The client updates its map (redis-py
  reloads the whole map with `CLUSTER SLOTS`) and sends everything for that slot there.

A client that follows neither sees errors; a client that treats ASK like MOVED moves its
map too early and is sent back and forth between the two nodes.

| Environment variable | What it is |
|---|---|
| `REDIS_CLUSTER_URL` | one node of this run's cluster |
| `REDIS_PASSWORD` | the password of every node |

### The task

The 200 `item:{hot}:<n>` keys are all in slot 6093 (the hash tag), on `node-2`. `main.py`
reads random items for 7 seconds with a small home-made cluster client. While it runs,
the lab migrates slot 6093 to `node-1`: half the keys move after about 3 s, the rest at
about 5 s, when the slot changes owner. Make the reader work through the migration, and
print one JSON line with:

- `reads`: reads that returned an item; `errors`: reads that did not (0 is the goal);
- `ask` and `moved`: how many ASK and MOVED replies your program received.

Fix the home-made client, or replace it with `redis.cluster.RedisCluster`; the counts are
needed either way.

## Common traps

- **Treating ASK as MOVED.** The map points at node-1 while node-1 does not own the slot yet;
  node-1 answers MOVED back to node-2.
- **Sending ASKING on a different connection** from the command. `ASKING` is a flag on the
  connection for its next command only.

## Try it

Run the starter: its first error is printed. Handle that reply, and run it again.

### What to look for

In **Commands**, filter on `GET`: up to about 3 s everything is answered by `node-2`. Then
some `GET`s on `node-2` end in `ASK`, each followed by `ASKING` and the `GET` on `node-1`.
At about 5 s one `GET` ends in `MOVED`, and from then on every read goes to `node-1`.
