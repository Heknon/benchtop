"""Replication, WAIT, Sentinel failover and split brain on Redis 8.2.13, from the client side."""

import threading
import time

import redis
from redis.sentinel import Sentinel
from _lab import LabThread, port, show

lt = LabThread()

# --- stale reads from a replica (replication link delayed 200 ms by the tap)
sb, st = lt.sandbox({"topology": "replicated", "replicas": 1})
P = dict(host=st["host"], password=sb.password, decode_responses=True)
primary = redis.Redis(port=port(st, "primary"), **P)
replica = redis.Redis(port=port(st, "replica-1"), **P)
lt.op(sb, "delay", node="primary", ms=200, internal=True)
time.sleep(0.3)
primary.set("cart:1", "3 items")
show("replica read right after a write on the primary (200 ms link)", replica.get("cart:1"))
time.sleep(0.5)
show("replica read 500 ms later", replica.get("cart:1"))
try:
    replica.set("cart:1", "x")
except redis.exceptions.ReadOnlyError as e:
    show("write to a replica", str(e)[:60])
primary.set("cart:2", "1 item")
t = time.perf_counter()
acked = primary.wait(1, 2000)
show("WAIT 1 2000 after a write: replicas acked / ms", (acked, round((time.perf_counter() - t) * 1000)))
show("replica read after WAIT returned 1", replica.get("cart:2"))
lt.op(sb, "isolate", node="primary")
primary.set("cart:3", "x")
t = time.perf_counter()
show("WAIT 1 500 with the replica cut off returns", (primary.wait(1, 500), round((time.perf_counter() - t) * 1000)))
lt.op(sb, "heal", node="primary")
lt.op(sb, "delay", node="primary", ms=0, internal=True)

# min-replicas-to-write: a primary refuses writes when no replica is in sync
primary.config_set("min-replicas-to-write", 1)
primary.config_set("min-replicas-max-lag", 2)
lt.op(sb, "isolate", node="primary")
time.sleep(3.5)
try:
    primary.set("cart:4", "x")
    show("write with min-replicas-to-write 1 and the replica cut off", "accepted")
except redis.ResponseError as e:
    show("write with min-replicas-to-write 1 and the replica cut off", str(e)[:70])
lt.destroy(sb)

# --- Sentinel: discovery, failover seen by a client, how long writes fail
sb, st = lt.sandbox({"topology": "sentinel", "sentinel": {"down_after_ms": 1500, "failover_timeout_ms": 6000}})
sentinels = [(st["host"], port(st, f"sentinel-{i}")) for i in (1, 2, 3)]
sen = Sentinel(sentinels, sentinel_kwargs={"password": sb.password}, password=sb.password, decode_responses=True, socket_timeout=0.5)
show("SENTINEL get-master-addr-by-name", sen.discover_master("lab"))
show("primary's tap port", port(st, "primary"))
m = sen.master_for("lab", socket_timeout=0.5)
m.set("k", 0)
errors, first_err, recovered = [], None, None
lt.op(sb, "kill", node="primary")
t0 = time.time()
while time.time() - t0 < 20:
    try:
        m.incr("k")
        if first_err and not recovered:
            recovered = time.time() - t0
            break
    except (redis.ConnectionError, redis.TimeoutError, redis.exceptions.ReadOnlyError) as e:
        errors.append(type(e).__name__)
        first_err = first_err or time.time() - t0
    time.sleep(0.05)
show("errors the client saw during failover (kinds)", sorted(set(errors)))
show("writes failed for about (s)", round(recovered, 1) if recovered else None)
show("new primary", sen.discover_master("lab"))
lt.destroy(sb)

# --- Split brain: old primary cut off from Sentinels and replicas keeps taking writes; they are lost
sb, st = lt.sandbox({"topology": "sentinel", "sentinel": {"down_after_ms": 1500, "failover_timeout_ms": 6000}})
P = dict(host=st["host"], password=sb.password, decode_responses=True)
old = redis.Redis(port=port(st, "primary"), **P)  # a client that already holds a connection
old.set("booking:count", 0)
sen = Sentinel([(st["host"], port(st, f"sentinel-{i}")) for i in (1, 2, 3)], sentinel_kwargs={"password": sb.password}, password=sb.password, decode_responses=True)
lt.op(sb, "isolate", node="primary")
def current():
    try:
        return sen.discover_master("lab")[1]
    except redis.sentinel.MasterNotFoundError:
        return None  # Sentinels see the primary as down and have not promoted anyone yet


import redis.sentinel  # noqa: E402

deadline = time.time() + 20
while time.time() < deadline and current() in (port(st, "primary"), None):
    old.incr("booking:count")  # acknowledged by the isolated old primary
    time.sleep(0.05)
during = int(old.get("booking:count"))
show("writes acknowledged by the old primary while isolated", during)
new_addr = sen.discover_master("lab")
show("Sentinel promoted", new_addr)
lt.op(sb, "heal", node="primary")
t0 = time.time()
while time.time() - t0 < 30 and old.info("replication")["role"] != "slave":
    time.sleep(0.2)  # Sentinel turns the old primary into a replica of the new one
show("old primary's role after healing / seconds until Sentinel demoted it", (old.info("replication")["role"], round(time.time() - t0, 1)))
time.sleep(1)
show("booking:count after healing (writes during the split are gone)", old.get("booking:count"))
lt.destroy(sb)
