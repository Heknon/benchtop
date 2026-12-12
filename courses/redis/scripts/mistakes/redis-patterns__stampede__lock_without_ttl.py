# expect: fail lock.*TTL|TTL.*lock
# takes the rebuild lock with SET NX but no TTL: a reader that dies while rebuilding blocks the page for ever
import json
import os
import random
import threading
import time

import redis

import eventdb

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True, max_connections=300)
CACHE_TTL = 3      # seconds; pages may be a few seconds old
JITTER = 2         # up to 2 s more, so pages cached together don't expire together


def get_event(event_id) -> dict:
    key = f"cache:event:{event_id}"
    for _ in range(100):  # wait for another reader's rebuild for up to about 2 s
        cached = r.get(key)
        if cached is not None:
            return json.loads(cached)
        # One reader per key rebuilds; the lock expires by itself if that reader dies.
        if r.set(f"rebuild:{key}", "1", nx=True):
            try:
                cached = r.get(key)  # someone may have rebuilt it between our GET and our lock
                if cached is not None:
                    return json.loads(cached)
                row = eventdb.fetch_event(event_id)
                r.set(key, json.dumps(row), px=int((CACHE_TTL + random.uniform(0, JITTER)) * 1000))
                return row
            finally:
                r.delete(f"rebuild:{key}")
        time.sleep(0.02)
    return eventdb.fetch_event(event_id)  # the rebuild is stuck: serve this reader from the database


# ---- the traffic (no need to change anything below) ----
threading.stack_size(256 * 1024)  # 200 threads fit in the run's memory limit
EVENTS = range(1, 21)
warm = [threading.Thread(target=get_event, args=(i,)) for i in EVENTS]
for t in warm:  # warm-up: every page cached at the same moment
    t.start()
for t in warm:
    t.join()
ttls = [r.pttl(f"cache:event:{i}") for i in EVENTS]
print(f"TTLs after warm-up: {min(ttls)}..{max(ttls)} ms")

deadline = time.time() + 8  # wait until every cached page has expired
while time.time() < deadline and r.exists(*[f"cache:event:{i}" for i in EVENTS]):
    time.sleep(0.05)

errors, wrong = [], 0
barrier = threading.Barrier(200, timeout=10)


def reader(n: int) -> None:
    global wrong
    event_id = n % 20 + 1
    barrier.wait()
    try:
        row = get_event(event_id)
        if row.get("title") != f"Event {event_id}":
            wrong += 1
    except Exception as e:
        errors.append(f"{type(e).__name__}: {e}")


threads = [threading.Thread(target=reader, args=(n,)) for n in range(200)]
for t in threads:
    t.start()
for t in threads:
    t.join()
for e in errors[:3]:
    print("reader error:", e)
print(json.dumps({"readers": 200, "errors": len(errors), "wrong": wrong, "ttl_spread_ms": max(ttls) - min(ttls)}))
