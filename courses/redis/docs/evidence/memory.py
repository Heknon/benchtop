"""Memory, eviction and durability on Redis 8.2.13: what an application sees."""

import os
import signal
import time

import redis
from _lab import LabThread, port, show

lt = LabThread()


def client(sb, st, name="redis"):
    return redis.Redis(host=st["host"], port=port(st, name), password=sb.password, decode_responses=True)


# --- volatile-lru with keys that have no TTL: nothing can be evicted, writes fail
sb, st = lt.sandbox({"topology": "standalone", "config": {"maxmemory": "4mb", "maxmemory-policy": "volatile-lru"}})
r = client(sb, st)
err = None
for i in range(100000):
    try:
        r.set(f"cache:{i}", "x" * 100)
    except redis.exceptions.OutOfMemoryError as e:
        err = (i, str(e))
        break
show("volatile-lru, keys without TTL: first failure at key", err)
show("reads still work after OOM", r.get("cache:1") is not None)
show("DEL still works after OOM", r.delete("cache:1"))
lt.destroy(sb)

# --- allkeys-lru: sessions (data you can't lose) evicted along with cache
sb, st = lt.sandbox({"topology": "standalone", "config": {"maxmemory": "4mb", "maxmemory-policy": "allkeys-lru"}})
r = client(sb, st)
for i in range(200):
    r.set(f"session:{i}", "user-data" * 4)
for i in range(60000):
    r.set(f"page:{i}", "x" * 100)
alive = sum(1 for i in range(200) if r.exists(f"session:{i}"))
show("allkeys-lru: sessions still present out of 200 after cache filled memory", alive)
show("evicted_keys", r.info("stats")["evicted_keys"])
lt.destroy(sb)

# --- volatile-ttl / volatile-lru with sessions without TTL and cache with TTL: sessions survive
sb, st = lt.sandbox({"topology": "standalone", "config": {"maxmemory": "4mb", "maxmemory-policy": "volatile-lru"}})
r = client(sb, st)
for i in range(200):
    r.set(f"session:{i}", "user-data" * 4)
for i in range(60000):
    r.set(f"page:{i}", "x" * 100, ex=3600)
alive = sum(1 for i in range(200) if r.exists(f"session:{i}"))
show("volatile-lru: sessions (no TTL) still present out of 200", alive)
show("evicted_keys", r.info("stats")["evicted_keys"])
lt.destroy(sb)

# --- encodings: listpack to hashtable
sb, st = lt.sandbox({"topology": "standalone", "config": {"maxmemory": "64mb"}})
r = client(sb, st)
for i in range(512):
    r.hset("h:small", f"f{i}", i)
show("hash with 512 fields: encoding / MEMORY USAGE", (r.object("encoding", "h:small"), r.memory_usage("h:small")))
r.hset("h:small", "f512", 512)
show("hash with 513 fields: encoding / MEMORY USAGE", (r.object("encoding", "h:small"), r.memory_usage("h:small")))
r.hset("h:long", "f", "x" * 65)
show("hash with one 65-byte value: encoding", r.object("encoding", "h:long"))
show("config hash-max-listpack-entries / value", (r.config_get("hash-max-listpack-entries"), r.config_get("hash-max-listpack-value")))

# --- big key: DEL blocks, UNLINK does not
def big(name):
    with r.pipeline(transaction=False) as p:
        for i in range(0, 1_000_000, 10000):
            p.hset(name, mapping={f"f{j}": j for j in range(i, i + 10000)})
        p.execute()


r.config_set("maxmemory", "200mb")
big("big:1")
show("HLEN big:1", r.hlen("big:1"))
t = time.perf_counter()
r.delete("big:1")
show("DEL of a 1M-field hash: ms", round((time.perf_counter() - t) * 1000, 1))
big("big:2")
t = time.perf_counter()
r.unlink("big:2")
show("UNLINK of a 1M-field hash: ms", round((time.perf_counter() - t) * 1000, 2))
r.hset("big:3", mapping={f"f{j}": j for j in range(100000)})
r.slowlog_reset()
r.hgetall("big:3")
show("server time of HGETALL on a 100k-field hash (SLOWLOG, microseconds)", r.slowlog_get(1)[0]["duration"])
show("lazyfree-lazy-user-del default", r.config_get("lazyfree-lazy-user-del"))
lt.destroy(sb)

# --- durability: kill -9 with no persistence, with AOF everysec, after SAVE
for label, cfg in (("no persistence", {}), ("appendonly yes, everysec", {"appendonly": "yes", "appendfsync": "everysec"}), ("appendonly yes, always", {"appendonly": "yes", "appendfsync": "always"})):
    sb, st = lt.sandbox({"topology": "standalone", "config": cfg})
    r = client(sb, st)
    for i in range(1000):
        r.set(f"order:{i}", i)
    node = sb.nodes["redis"]
    lt.op(sb, "kill", node="redis")
    lt.op(sb, "start", node="redis")
    r = client(sb, st)
    show(f"keys after kill -9 and restart ({label})", r.dbsize())
    lt.destroy(sb)

sb, st = lt.sandbox({"topology": "standalone", "config": {"save": "3600 1"}})
r = client(sb, st)
for i in range(1000):
    r.set(f"order:{i}", i)
r.save()
for i in range(1000, 1500):
    r.set(f"order:{i}", i)
lt.op(sb, "kill", node="redis")
lt.op(sb, "start", node="redis")
r = client(sb, st)
show("keys after SAVE at 1000, 500 more writes, then kill -9 (RDB only)", r.dbsize())
lt.destroy(sb)

sb, st = lt.sandbox({"topology": "standalone", "config": {"appendonly": "yes", "appendfsync": "everysec"}})
r = client(sb, st)
r.set("x", 1)
time.sleep(1.5)
r.set("y", 1)
show("WAITAOF 1 0 1000 (local fsynced, replicas)", r.waitaof(1, 0, 1000))
lt.destroy(sb)
