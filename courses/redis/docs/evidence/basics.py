"""Basics on Redis 8.2.13 + redis-py 8.2.0: TTL semantics, types, KEYS vs SCAN,
round trips and pipelines, lost updates from GET+SET, connection reuse."""

import threading
import time

import redis
from _lab import LabThread, port, show

lt = LabThread()
sb, st = lt.sandbox({"topology": "standalone"})
r = redis.Redis(host=st["host"], port=port(st, "redis"), password=sb.password, decode_responses=True)

# --- TTL semantics
r.set("session:1", "a", ex=100)
show("TTL after SET EX 100", r.ttl("session:1"))
r.set("session:1", "b")
show("TTL after a plain SET on the same key (TTL is cleared)", r.ttl("session:1"))
r.set("session:1", "c", ex=100)
r.set("session:1", "d", keepttl=True)
show("TTL after SET ... KEEPTTL", r.ttl("session:1"))
show("TTL of a key with no expiry", r.ttl("session:1") if r.persist("session:1") else None)
show("TTL of a missing key", r.ttl("nope"))
r.set("c", 5, ex=100)
r.incr("c")
show("TTL after INCR (kept)", r.ttl("c"))
r.expire("c", 100)
r.rename("c", "c2")
show("TTL after RENAME (moves with the key)", r.ttl("c2"))

# --- types and errors
r.rpush("list:1", "x")
try:
    r.get("list:1")
except redis.ResponseError as e:
    show("GET on a list", e)
r.set("price", "9.99")
try:
    r.incr("price")
except redis.ResponseError as e:
    show("INCR on '9.99'", e)
show("GET of a missing key", r.get("missing"))
show("decode_responses=False returns", type(redis.Redis(host=st["host"], port=port(st, "redis"), password=sb.password).get("price")).__name__)

# --- KEYS vs SCAN on 1M keys
with r.pipeline(transaction=False) as p:
    for i in range(1_000_000):
        p.set(f"user:{i}", i)
        if i % 10000 == 9999:
            p.execute()
    p.execute()
t = time.perf_counter()
n = len(r.keys("user:99999*"))
show("KEYS user:99999* on 1,000,000 keys: ms", round((time.perf_counter() - t) * 1000))
show("KEYS matches", n)
t = time.perf_counter()
cursor, batch = r.scan(0, match="user:99999*", count=1000)
show("one SCAN call (COUNT 1000): ms", round((time.perf_counter() - t) * 1000, 2))
show("one SCAN call returned (may be 0 even though keys match)", len(batch))
found = set(r.scan_iter(match="user:99999*", count=1000))
show("scan_iter total matches", len(found))
slow = r.slowlog_get(5)
show("SLOWLOG top command", [" ".join(map(str, e["command"].split()[:2])) if isinstance(e["command"], str) else e["command"] for e in slow][:2])
r.flushall()

# --- round trips: 1000 SETs one by one vs a pipeline, with 1 ms added each way by the tap
lt.op(sb, "delay", node="redis", ms=1)
t = time.perf_counter()
for i in range(200):
    r.set(f"k{i}", i)
one = time.perf_counter() - t
t = time.perf_counter()
with r.pipeline(transaction=False) as p:
    for i in range(200):
        p.set(f"k{i}", i)
    p.execute()
piped = time.perf_counter() - t
show("200 SETs one at a time with 2 ms RTT: s", round(one, 3))
show("200 SETs in one pipeline: s", round(piped, 3))
lt.op(sb, "heal", node="redis")

# --- lost updates: GET then SET from 4 threads vs INCR
r.set("views", 0)
r.set("views2", 0)


def get_set():
    c = redis.Redis(host=st["host"], port=port(st, "redis"), password=sb.password)
    for _ in range(500):
        v = int(c.get("views"))
        c.set("views", v + 1)


def incr():
    c = redis.Redis(host=st["host"], port=port(st, "redis"), password=sb.password)
    for _ in range(500):
        c.incr("views2")


for fn in (get_set, incr):
    ts = [threading.Thread(target=fn) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
show("4 threads x 500 GET+SET increments, final value (2000 expected)", r.get("views"))
show("4 threads x 500 INCR, final value", r.get("views2"))

# --- connections: a new client per request vs one shared client
before = int(r.info("stats")["total_connections_received"])
for i in range(50):
    c = redis.Redis(host=st["host"], port=port(st, "redis"), password=sb.password)
    c.get("views")
    c.close()
mid = int(r.info("stats")["total_connections_received"])
shared = redis.Redis(host=st["host"], port=port(st, "redis"), password=sb.password)
for i in range(50):
    shared.get("views")
after = int(r.info("stats")["total_connections_received"])
show("connections opened by 50 requests, new client each time", mid - before)
show("connections opened by 50 requests, one shared client", after - mid)
recs = [x for x in sb.records if x["cmd"] == "CLIENT|SETINFO"]
show("redis-py sends CLIENT SETINFO on connect (records)", len(recs) > 0)
lt.destroy(sb)
