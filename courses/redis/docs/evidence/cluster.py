"""Redis Cluster from the client side on Redis 8.2.13 + redis-py 8.2.0."""

import time

import redis
from redis.cluster import RedisCluster
from _lab import LabThread, port, show

lt = LabThread()
sb, st = lt.sandbox({"topology": "cluster"})
H, PW = st["host"], sb.password
rc = RedisCluster(host=H, port=port(st, "node-1"), password=PW, decode_responses=True)

show("CLUSTER KEYSLOT user:1 / user:2", (rc.cluster_keyslot("user:1"), rc.cluster_keyslot("user:2")))
show("CLUSTER KEYSLOT {user:1}:cart / {user:1}:profile", (rc.cluster_keyslot("{user:1}:cart"), rc.cluster_keyslot("{user:1}:profile")))
show("KEYSLOT of {}x (empty braces do not count as a tag) vs x", (rc.cluster_keyslot("{}x"), rc.cluster_keyslot("x")))

# --- a plain client talking to one node: MOVED
plain = redis.Redis(host=H, port=port(st, "node-1"), password=PW, decode_responses=True)
for k in ("user:1", "user:2", "user:3", "user:4"):
    try:
        plain.set(k, 1)
        show(f"plain SET {k} on node-1", "OK (slot is on node-1)")
    except redis.ResponseError as e:
        show(f"plain SET {k} on node-1", str(e))

# --- multi-key commands across slots
try:
    plain.execute_command("MSET", "user:1", "a", "user:2", "b")
except redis.ResponseError as e:
    show("MSET across slots on one node", str(e)[:70])
show("redis-py RedisCluster mset_nonatomic across slots", rc.mset_nonatomic({"user:1": "a", "user:2": "b"}))
try:
    rc.execute_command("MSET", "user:1", "a", "user:2", "b")
except Exception as e:
    show("RedisCluster MSET across slots", f"{type(e).__name__}: {str(e)[:70]}")
show("MSET with a hash tag", rc.mset({"{user:1}:a": 1, "{user:1}:b": 2}))
try:
    rc.eval("return redis.call('GET', KEYS[1]) .. redis.call('GET', KEYS[2])", 2, "user:1", "user:2")
except Exception as e:
    show("EVAL with keys in two slots", f"{type(e).__name__}: {str(e)[:80]}")
try:
    p = rc.pipeline(transaction=True)
    p.set("user:1", 1)
    p.set("user:2", 2)
    p.execute()
except Exception as e:
    show("transactional pipeline across slots", f"{type(e).__name__}: {str(e)[:80]}")
p = rc.pipeline(transaction=False)
for i in range(30):
    p.set(f"item:{i}", i)
p.execute()
rec = [r for r in sb.records if r["cmd"] == "SET" and str(r["args"][0]).startswith("item:")]
show("30-key non-transactional pipeline: nodes it touched", sorted({r["node"] for r in rec}))

# --- ASK during a slot migration
slot = rc.cluster_keyslot("user:1")
owner = next(n for n in ("node-1", "node-2", "node-3") if True)
lt.op(sb, "migrate_begin", slot=slot)
lt.op(sb, "migrate_keys", slot=slot, count=1000)
before = len(sb.records)
show("RedisCluster GET user:1 mid-migration", rc.get("user:1"))
seen = [(r["node"], r["cmd"], r.get("err")) for r in sb.records[before:]]
show("what the client sent for that GET (node, command, error)", seen)
try:
    rc.execute_command("MGET", "user:1", "{user:1}:a")
except Exception as e:
    show("MGET mid-migration, keys split between nodes", f"{type(e).__name__}: {str(e)[:60]}")
lt.op(sb, "migrate_end", slot=slot)
before = len(sb.records)
rc.get("user:1")
show("first GET after the migration finished (MOVED then retry)", [(r["node"], r.get("err")) for r in sb.records[before:]])

# --- a primary dies: writes to its slots fail until a replica is promoted
nodes = {n["name"]: n for n in st["nodes"]}
victim_slot_key = "user:2"
v_slot = rc.cluster_keyslot(victim_slot_key)
victim = rc.nodes_manager.get_node_from_slot(v_slot)
victim_name = next(n for n, x in nodes.items() if x["port"] == victim.port)
lt.op(sb, "kill", node=victim_name)
t0 = time.time()
fails, first_ok, kinds = 0, None, set()
other_ok = 0
while time.time() - t0 < 20:
    try:
        rc.set(victim_slot_key, "x")
        first_ok = time.time() - t0
        break
    except Exception as e:
        kinds.add(type(e).__name__)
        fails += 1
    try:
        rc.set("user:1", "y")  # a key on another primary
        other_ok += 1
    except Exception:
        pass
    time.sleep(0.1)
show(f"writes to a slot of the killed primary failed for (s), error kinds", (round(first_ok, 1) if first_ok else None, sorted(kinds)))
show("meanwhile writes to another primary's slot succeeded", other_ok)
show("cluster_state after promotion", rc.cluster_info()["cluster_state"])
lt.destroy(sb)

# --- full coverage off: the rest of the cluster keeps serving when a whole shard is gone
sb, st = lt.sandbox({"topology": "cluster", "cluster": {"require_full_coverage": "no", "node_timeout_ms": 2000}})
rc = RedisCluster(host=st["host"], port=port(st, "node-1"), password=sb.password, decode_responses=True)
lt.op(sb, "kill", node="node-2")
lt.op(sb, "kill", node="node-5")  # node-2's replica
time.sleep(5)
ok = err = 0
for i in range(100):
    try:
        rc.set(f"k:{i}", i)
        ok += 1
    except Exception:
        err += 1
show("cluster-require-full-coverage no, one shard gone: writes ok / failed out of 100", (ok, err))
lt.destroy(sb)
