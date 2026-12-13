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

An operator adds a new shard or rebalances a hot node while your cluster is serving live
traffic. Resharding moves one hash slot at a time, and moving a slot happens **key by
key** over several seconds. Midway through, half of a slot's keys are still on the old
node while the other half are already on the new node.

## ASK vs MOVED redirects

Redis Cluster uses two distinct redirect replies to guide clients through a live
migration without downtime:

```text
migrating (node-2)            importing (node-1)
GET item:{hot}:17 -> "stock 17"  (still on node-2)
GET item:{hot}:42 -> ASK 6093 <node-1>
                              ASKING
                              GET item:{hot}:42 -> "stock 42"
--- migration finishes: node-1 now owns slot 6093 ---
GET item:{hot}:9  -> MOVED 6093 <node-1>
                              (reload slot map)
                              GET item:{hot}:9  -> "stock 9"
```

The difference between the two is critical:

- **`ASK <slot> <host:port>` is one-shot (temporary).** The migrating node (`node-2`)
  sends `ASK` when a single key has already moved to the importing node (`node-1`), while
  slot 6093 itself still belongs to `node-2`.
  - Send `ASKING` followed immediately by the command **on the same TCP connection** to
    `node-1`. `ASKING` sets a one-command flag telling `node-1` "serve this importing slot
    for my next command." Without `ASKING`, `node-1` rejects the read with `MOVED` back to
    `node-2`.
  - **Do not update your slot map.** Other keys in slot 6093 are still on `node-2`.
- **`MOVED <slot> <host:port>` is permanent.** Once every key finishes moving, ownership
  flips to `node-1`. The next request to `node-2` returns `MOVED`, telling the client to
  refresh its slot map (`CLUSTER SLOTS` / `CLUSTER SHARDS`) and route all future commands
  for slot 6093 directly to `node-1`.

## Handling redirects in Python

If you handle `ASK` manually in a custom client, use a non-transactional pipeline on the
importing node so `ASKING` and `GET` travel over the same socket, and **catch
`MovedError` before `AskError`** (in `redis-py`, `MovedError` inherits from `AskError`):

```python
except redis.exceptions.MovedError:
    seen["moved"] += 1
    load_slots()
    return node(slot_map[slot]).get(key)
except redis.exceptions.AskError as e:
    seen["ask"] += 1
    pipe = node(f"{e.host}:{e.port}").pipeline(transaction=False)
    pipe.execute_command("ASKING")
    pipe.get(key)
    return pipe.execute()[1]
```

Alternatively, `redis.cluster.RedisCluster` handles both `ASK` and `MOVED` automatically.
If you use `RedisCluster`, you can still count exact redirects sent by the cluster via
`rc.info("errorstats", target_nodes=RedisCluster.PRIMARIES)`, which reports
`errorstat_ASK` and `errorstat_MOVED` counts on each primary.

| Environment variable | What it is |
|---|---|
| `REDIS_CLUSTER_URL` | address of one node in this cluster |
| `REDIS_PASSWORD` | password for every node in the cluster |

## Common traps

- **Updating the slot map on `ASK`.** Pointing slot 6093 at `node-1` before migration
  completes makes `node-1` bounce every request for unmigrated keys back to `node-2` with
  `MOVED`.
- **Sending `ASKING` and `GET` as separate calls.** A connection pool can hand them two
  different sockets; `ASKING` only applies to the next command on the *same* connection.
- **Catching `AskError` before `MovedError`.** Because `MovedError` is a subclass of
  `AskError` in `redis-py`, putting `except AskError:` first swallows `MovedError` and
  stops your client from ever updating its slot map.

## Try it

200 keys (`item:{hot}:0` through `item:{hot}:199`) all live in slot 6093 on `node-2`.
`main.py` reads random items for 7 seconds using a small custom cluster client. While it
runs, the lab migrates slot 6093 to `node-1`: half the keys move around 2.5–3 s, and the
rest finish around 4.5–5 s when ownership switches to `node-1`.

1. Run the starter first and inspect the `AskError` it prints once keys start moving.
2. Either add `AskError` handling to `get()` in `main.py` (sending `ASKING` + `GET` on the
   same connection to `e.host:e.port`, without reloading `slot_map`), or switch to
   `RedisCluster` and diff `INFO errorstats` before and after the loop.
3. Keep the final JSON line reporting `reads`, `errors` (`0` is the goal), `ask`, and
   `moved`.

### What to look for

In the **Commands** tab, filter on `GET`: for the first ~2.5 s, every `GET` succeeds on
`node-2`. Then `GET`s for migrated keys return `ASK` on `node-2`, each immediately
followed by `ASKING` and `GET` on `node-1`. Around 5 s, a single `GET` on `node-2` returns
`MOVED`, the client reloads its slot map, and every read after that goes straight to
`node-1`.
