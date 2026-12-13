"""Streams, consumer groups, pub/sub and keyspace notifications on Redis 8.2.13."""

import threading
import time

import redis
from _lab import LabThread, port, show

lt = LabThread()
sb, st = lt.sandbox({"topology": "standalone", "config": {"client-output-buffer-limit": "pubsub 64kb 32kb 2"}})
P = dict(host=st["host"], port=port(st, "redis"), password=sb.password, decode_responses=True)
r = redis.Redis(**P)

# --- consumer groups: unacknowledged entries stay pending, XAUTOCLAIM hands them over
for i in range(10):
    r.xadd("orders", {"order": i})
r.xgroup_create("orders", "billing", id="0")
got = r.xreadgroup("billing", "worker-1", {"orders": ">"}, count=5)
show("worker-1 read", len(got[0][1]) if isinstance(got, list) else len(got["orders"][0]))
# worker-1 crashes without XACK
pending = r.xpending("orders", "billing")
show("XPENDING summary after worker-1 died", {k: pending[k] for k in ("pending", "consumers")})
again = r.xreadgroup("billing", "worker-2", {"orders": ">"}, count=10)
n2 = len(again[0][1]) if isinstance(again, list) else len(again["orders"][0])
show("worker-2 reading '>' gets only never-delivered entries", n2)
time.sleep(0.2)
claimed = r.xautoclaim("orders", "billing", "worker-2", min_idle_time=100, start_id="0-0")
show("XAUTOCLAIM by worker-2 (min-idle 100 ms) claimed (worker-1's 5 and its own 5, all idle > 100 ms)", len(claimed[1]))
detail = r.xpending_range("orders", "billing", min="-", max="+", count=10)
show("delivery counts after the claim", sorted({d["times_delivered"] for d in detail}))
r.xack("orders", "billing", *[d["message_id"] for d in detail])
show("pending after XACK", r.xpending("orders", "billing")["pending"])

# --- trimming
for i in range(2000):
    r.xadd("events", {"i": i}, maxlen=1000, approximate=True)
show("XLEN after 2000 XADD MAXLEN ~ 1000 (approximate trim keeps more)", r.xlen("events"))
for i in range(2000):
    r.xadd("events2", {"i": i}, maxlen=1000, approximate=False)
show("XLEN with exact MAXLEN 1000", r.xlen("events2"))

# --- pub/sub: no subscriber, no message; nothing is stored
show("PUBLISH with no subscribers returns", r.publish("seat-updates", "hello"))
ps = r.pubsub()
ps.subscribe("seat-updates")
ps.get_message(timeout=1)
show("PUBLISH with one subscriber returns", r.publish("seat-updates", "hello again"))
msg = ps.get_message(timeout=1)
show("subscriber got", msg["data"] if msg else None)
ps.close()

# --- a slow subscriber is disconnected by client-output-buffer-limit pubsub
slow = redis.Redis(**P).pubsub()
slow.subscribe("firehose")
slow.get_message(timeout=1)
before = r.info("stats").get("client_output_buffer_limit_disconnections", "n/a")
with r.pipeline(transaction=False) as p:
    for i in range(20000):
        p.publish("firehose", "x" * 1000)  # 20 MB; the subscriber never reads
    p.execute()
time.sleep(0.5)
after = r.info("stats").get("client_output_buffer_limit_disconnections", "n/a")
show("client_output_buffer_limit_disconnections before / after", (before, after))
try:
    for _ in range(4000):
        slow.get_message(timeout=0.01)
    show("slow subscriber", "still connected")
except redis.ConnectionError as e:
    show("slow subscriber after the burst", type(e).__name__)

# --- keyspace notifications: off by default; expired events fire when the key is actually removed
show("notify-keyspace-events default", r.config_get("notify-keyspace-events"))
r.config_set("notify-keyspace-events", "Ex")
ks = r.pubsub()
ks.psubscribe("__keyevent@0__:expired")
ks.get_message(timeout=1)
r.set("hold:1", "x", px=200)
t0 = time.time()
m = None
while time.time() - t0 < 3:
    m = ks.get_message(timeout=0.1)
    if m and m["type"] == "pmessage":
        break
show("expired event for a 200 ms key arrived after ms", round((time.time() - t0) * 1000) if m else None)
lt.destroy(sb)
