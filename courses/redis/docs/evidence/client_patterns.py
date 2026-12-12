"""Client behaviour and patterns on Redis 8.2.13 + redis-py 8.2.0: retries, pools,
client-side caching, cache stampedes, rate limiters, modules."""

import threading
import time

import redis
from redis.backoff import ExponentialWithJitterBackoff
from redis.cache import CacheConfig
from redis.retry import Retry
from _lab import LabThread, port, show

lt = LabThread()
sb, st = lt.sandbox({"topology": "standalone", "modules": True})
P = dict(host=st["host"], port=port(st, "redis"), password=sb.password, decode_responses=True)
r = redis.Redis(**P)

# --- default retries: a timed-out INCR is sent again
show("redis-py default retry on a new client", (type(r.get_retry()).__name__, r.get_retry().get_retries() if hasattr(r.get_retry(), "get_retries") else r.get_retry()._retries))
r.set("orders:count", 0)
c = redis.Redis(**P, socket_timeout=0.2)
c.ping()  # connected before the server stalls
lt.op(sb, "debug_sleep", node="redis", seconds=0.6)  # the server stops answering for 0.6 s
time.sleep(0.05)
t = time.perf_counter()
try:
    c.incr("orders:count")
    show("INCR with socket_timeout 0.2 s during a 0.6 s stall", f"returned after {time.perf_counter() - t:.2f} s")
except redis.TimeoutError as e:
    show("INCR with socket_timeout 0.2 s during a 0.6 s stall", type(e).__name__)
time.sleep(1)
show("orders:count after that one INCR call (it returned success)", r.get("orders:count"))
cmds = [x["cmd"] for x in sb.records if x["cmd"] == "INCRBY" or x["cmd"] == "INCR"]
show("INCR commands the client sent for that one call", len(cmds))
r.set("orders:count", 0)
c = redis.Redis(**P, socket_timeout=0.2, retry=Retry(ExponentialWithJitterBackoff(), 0))
c.ping()
lt.op(sb, "debug_sleep", node="redis", seconds=0.6)
time.sleep(0.05)
try:
    c.incr("orders:count")
except redis.TimeoutError:
    pass
time.sleep(1)
show("same with retries disabled (the call raised TimeoutError, the INCR still ran)", r.get("orders:count"))

show("redis-py ConnectionPool default max_connections", redis.ConnectionPool(**P).max_connections)
# --- pools
pool = redis.ConnectionPool(**P, max_connections=2)
pc = redis.Redis(connection_pool=pool)
held = [pool.get_connection(), pool.get_connection()]
try:
    pc.get("x")
except redis.exceptions.MaxConnectionsError as e:
    show("ConnectionPool(max_connections=2) with both in use", type(e).__name__)
for h in held:
    pool.release(h)
bpool = redis.BlockingConnectionPool(**P, max_connections=1, timeout=0.5)
bc = redis.Redis(connection_pool=bpool)
h = bpool.get_connection()
t = time.perf_counter()
try:
    bc.get("x")
except redis.ConnectionError as e:
    show("BlockingConnectionPool(max_connections=1, timeout=0.5) waited then raised", (type(e).__name__, round(time.perf_counter() - t, 2)))
bpool.release(h)

r.config_set("maxclients", 5)
conns, err = [], None
for i in range(10):
    try:
        x = redis.Redis(**P)
        x.ping()
        conns.append(x)
    except redis.ConnectionError as e:
        err = (i, type(e).__name__, str(e)[:60])
        break
show("maxclients 5: connection that failed", err)
for x in conns:
    x.close()
r.config_set("maxclients", 10000)

# --- client-side caching (RESP3 + CLIENT TRACKING) in redis-py
cached = redis.Redis(**P, protocol=3, cache_config=CacheConfig())
r.set("gig:7:title", "Night Shift")
before = len([x for x in sb.records if x["cmd"] == "GET"])
for _ in range(100):
    cached.get("gig:7:title")
after = len([x for x in sb.records if x["cmd"] == "GET"])
show("100 GETs with client-side caching: GETs that reached the server", after - before)
r.set("gig:7:title", "Night Shift (moved)")
time.sleep(0.2)
show("after another client changed the key, cached client reads", cached.get("gig:7:title"))
show("CLIENT TRACKING clients (tracking_clients)", r.info("stats").get("tracking_clients", r.info().get("tracking_clients")))

# --- cache stampede: 50 keys with the same TTL, 20 readers each, a 50 ms "database"
db_calls = 0
lock = threading.Lock()


def db(key):
    global db_calls
    with lock:
        db_calls += 1
    time.sleep(0.05)
    return "row"


def read(key, rr):
    v = rr.get(key)
    if v is None:
        v = db(key)
        rr.set(key, v, ex=1)
    return v


rr = redis.Redis(**P, max_connections=1000)
for i in range(50):
    rr.set(f"page:{i}", "row", ex=1)
time.sleep(1.1)  # every key expires at the same moment
ths = [threading.Thread(target=lambda i=i: read(f"page:{i % 50}", rr)) for i in range(1000)]
[t.start() for t in ths]
[t.join() for t in ths]
show("1000 reads of 50 just-expired keys: database calls (50 would be ideal)", db_calls)

# --- fixed-window rate limiter: INCR then EXPIRE in two calls leaves a key without TTL if the second never runs
r.incr("rl:user:9:20261212T1530")
show("TTL of a limiter key whose EXPIRE never ran", r.ttl("rl:user:9:20261212T1530"))

# --- modules
r.json().set("gig:7", "$", {"title": "Night Shift", "seats": 120, "tags": ["jazz"]})
r.json().numincrby("gig:7", "$.seats", -2)
show("JSON.GET $.seats after NUMINCRBY -2", r.json().get("gig:7", "$.seats"))
from redis.commands.search.field import NumericField, TagField, TextField  # noqa: E402
from redis.commands.search.index_definition import IndexDefinition, IndexType  # noqa: E402
from redis.commands.search.query import Query  # noqa: E402

r.ft("idx:gigs").create_index([TextField("$.title", as_name="title"), NumericField("$.seats", as_name="seats"), TagField("$.tags[*]", as_name="tags")],
                              definition=IndexDefinition(prefix=["gig:"], index_type=IndexType.JSON))
for i in range(20):
    r.json().set(f"gig:{100 + i}", "$", {"title": f"Show {i}", "seats": i * 10, "tags": ["rock" if i % 2 else "jazz"]})
time.sleep(0.3)
res = r.ft("idx:gigs").search(Query("@tags:{jazz} @seats:[100 +inf]").paging(0, 5))
show("FT.SEARCH @tags:{jazz} @seats:[100 +inf] total", res.total)
r.bf().create("seen:emails", 0.01, 10000)
r.bf().madd("seen:emails", *[f"user{i}@example.com" for i in range(10000)])
fp = sum(r.bf().mexists("seen:emails", *[f"other{i}@example.com" for i in range(2000)]))
show("Bloom filter (1% error, 10k items): false positives in 2000 unseen", fp)
for i in range(100000):
    pass
r.pfadd("visitors", *[f"u{i}" for i in range(100000)])
show("PFCOUNT of 100000 distinct (HyperLogLog, about 0.81% standard error)", r.pfcount("visitors"))
show("MEMORY USAGE visitors (HLL) vs a 100k set", (r.memory_usage("visitors"), (r.sadd("visitors:set", *[f"u{i}" for i in range(100000)]) and r.memory_usage("visitors:set"))))
r.execute_command("VADD", "gig:vec", "VALUES", 3, 0.1, 0.2, 0.3, "gig:1")
r.execute_command("VADD", "gig:vec", "VALUES", 3, 0.1, 0.25, 0.3, "gig:2")
r.execute_command("VADD", "gig:vec", "VALUES", 3, 0.9, 0.1, 0.0, "gig:3")
show("VSIM nearest to gig:1", r.execute_command("VSIM", "gig:vec", "ELE", "gig:1", "COUNT", 2))

# --- hash field expiry (7.4+)
r.hset("session:9", mapping={"user": "ana", "csrf": "t0k3n"})
r.hexpire("session:9", 1, "csrf")
time.sleep(1.2)
show("HGETALL after HEXPIRE 1 s on one field", r.hgetall("session:9"))
lt.destroy(sb)
