"""Two sites. Real: a cross-site replica (open-source Redis). Simulated: active-active
replication through the lab's sync agent (last writer wins; counters merge deltas or not)."""

import threading
import time

import redis
from _lab import LabThread, port, show

lt = LabThread()

# --- real: site-b replicates site-a over a 150 ms WAN; site-a is lost; site-b is promoted
sb, st = lt.sandbox({"topology": "sites", "sites": {"mode": "replica", "delay_ms": 150}})
P = dict(host=st["host"], password=sb.password, decode_responses=True)
a = redis.Redis(port=port(st, "site-a"), **P)
b = redis.Redis(port=port(st, "site-b"), **P)
a.set("payment:1", "captured")
show("site-b immediately after a write in site-a", b.get("payment:1"))
time.sleep(0.4)
show("site-b 400 ms later", b.get("payment:1"))
show("site-b master_link_status / lag", (b.info("replication")["master_link_status"], b.info("replication").get("master_last_io_seconds_ago")))
for i in range(200):
    a.set(f"payment:{i}", "captured")
lt.op(sb, "kill", node="site-a")  # the region is gone, mid-stream
lt.op(sb, "failover", node="site-b")
time.sleep(0.2)
have = sum(1 for i in range(200) if b.exists(f"payment:{i}"))
show("payments site-a acknowledged: 200; present on promoted site-b", have)
lt.destroy(sb)

# --- simulated active-active: both sites take a lock at the same time
sb, st = lt.sandbox({"topology": "sites", "sites": {"mode": "active", "delay_ms": 300, "counters": "merge"}})
P = dict(host=st["host"], password=sb.password, decode_responses=True)
a = redis.Redis(port=port(st, "site-a"), **P)
b = redis.Redis(port=port(st, "site-b"), **P)
ra = a.set("lock:seat:12", "client-in-site-a", nx=True, px=10000)
rb = b.set("lock:seat:12", "client-in-site-b", nx=True, px=10000)
show("SET NX on site-a / site-b within a few ms of each other", (ra, rb))
time.sleep(1.0)
show("after the WAN delay, the lock holds on site-a / site-b", (a.get("lock:seat:12"), b.get("lock:seat:12")))
show("sync agent conflicts", sb.agent.public()["stats"]["conflicts"])

# Lock taken on one site, checked on the other within the WAN delay
a.delete("lock:seat:20"); b.delete("lock:seat:20"); time.sleep(0.5)
a.set("lock:seat:20", "x", nx=True, px=10000)
show("site-b SET NX 50 ms after site-a took the lock", b.set("lock:seat:20", "y", nx=True, px=10000))
time.sleep(1.0)
a.delete("lock:seat:21"); time.sleep(0.5)
a.set("lock:seat:21", "x", nx=True, px=10000)
time.sleep(0.6)
show("site-b SET NX 600 ms after (lock had arrived)", b.set("lock:seat:21", "y", nx=True, px=10000))

# Counters: concurrent increments on both sites
def bump(c, n):
    for _ in range(n):
        c.incr("likes:gig:7")


ta, tb = threading.Thread(target=bump, args=(a, 300)), threading.Thread(target=bump, args=(b, 300))
ta.start(); tb.start(); ta.join(); tb.join()
time.sleep(1.5)
show("counters: merge — 300 INCR on each site, final value on a / b", (a.get("likes:gig:7"), b.get("likes:gig:7")))
lt.destroy(sb)

sb, st = lt.sandbox({"topology": "sites", "sites": {"mode": "active", "delay_ms": 300, "counters": "lww"}})
P = dict(host=st["host"], password=sb.password, decode_responses=True)
a = redis.Redis(port=port(st, "site-a"), **P)
b = redis.Redis(port=port(st, "site-b"), **P)
ta, tb = threading.Thread(target=bump, args=(a, 300)), threading.Thread(target=bump, args=(b, 300))
ta.start(); tb.start(); ta.join(); tb.join()
time.sleep(1.5)
show("counters: lww — 300 INCR on each site, final value on a / b", (a.get("likes:gig:7"), b.get("likes:gig:7")))

# Read-modify-write on a JSON-ish string from both sites: one update is lost
a.set("profile:9", "name=Ana")
time.sleep(0.6)
a.set("profile:9", a.get("profile:9") + ";city=Lisbon")
b.set("profile:9", b.get("profile:9") + ";tier=gold")
time.sleep(1.0)
show("profile:9 on a / b after concurrent edits", (a.get("profile:9"), b.get("profile:9")))

# WAN cut: both sides keep accepting writes, then converge when it heals
lt.op(sb, "wan", cut=True)
a.set("stock:gig:7", 10)
b.set("stock:gig:7", 4)
time.sleep(1)
show("during a WAN cut, stock on a / b", (a.get("stock:gig:7"), b.get("stock:gig:7")))
lt.op(sb, "wan", cut=False)
time.sleep(1.2)
show("after healing, stock on a / b", (a.get("stock:gig:7"), b.get("stock:gig:7")))
lt.destroy(sb)
