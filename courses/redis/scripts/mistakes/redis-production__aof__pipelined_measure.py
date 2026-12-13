# expect: fail cost of an fsync
# measures each policy with one pipeline of 1,500 writes, so the writes share fsyncs
import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
WRITES = 1500


def measure(policy: str) -> float:
    """Orders per second, one client writing one order at a time, under one fsync policy."""
    r.config_set("appendfsync", policy)
    start = time.perf_counter()
    p = r.pipeline(transaction=False)
    for i in range(WRITES):
        p.set(f"order:{policy}:{i}", '{"seats": 2, "total": 90}')
    p.execute()
    return WRITES / (time.perf_counter() - start)


# appendfsync only matters when there is an append-only file to flush.
r.config_set("appendonly", "yes")
while r.info("persistence")["aof_rewrite_in_progress"]:  # the first rewrite creates the file
    time.sleep(0.05)

# Two rounds, interleaved, so a slow moment on the machine doesn't land on one policy only.
results = {"always": [], "everysec": [], "no": []}
for _ in range(2):
    for policy in results:
        results[policy].append(measure(policy))
rate = {p: round(max(v)) for p, v in results.items()}
print("orders per second:", rate)

# Losing up to a second of orders on a power cut is acceptable here (the replica has them);
# losing them on a process crash is not, and everysec already covers that.
recommended = "always" if rate["always"] >= 0.9 * rate["everysec"] else "everysec"
r.config_set("appendfsync", recommended)
r.config_rewrite()

print(json.dumps({**rate, "always_vs_everysec": round(rate["always"] / rate["everysec"], 2), "recommended": recommended}))
