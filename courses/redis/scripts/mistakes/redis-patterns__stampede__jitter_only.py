# expect: fail one query per expired page
# adds TTL jitter but no rebuild lock: every reader that misses queries the database
import json
import random
import os
import threading
import time

import redis

import eventdb

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True, max_connections=300)
CACHE_TTL = 3  # seconds; pages may be a few seconds old


def get_event(event_id) -> dict:
    key = f"cache:event:{event_id}"
    cached = r.get(key)
    if cached is not None:
        return json.loads(cached)
    # TODO: when a page expires, every reader that misses queries the database at once.
    # Let one reader per key rebuild it while the others wait for its result, and stop
    # pages that were cached together from expiring together.
    row = eventdb.fetch_event(event_id)
    r.set(key, json.dumps(row), px=int((CACHE_TTL + random.uniform(0, 2)) * 1000))
    return row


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
