# expect: fail counts every seat hold
# Stops SCANning at the first empty batch instead of when the cursor comes back as 0.
import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

t0 = time.perf_counter()
# SCAN walks the keyspace a slice at a time; scan_iter keeps calling it until the cursor is 0.
holds = set()
cursor = 0
while True:
    cursor, batch = r.scan(cursor, match="hold:*", count=1000)
    if not batch:  # nothing more to find
        break
    holds.update(batch)
elapsed_ms = (time.perf_counter() - t0) * 1000

print(f"searched {r.dbsize():,} keys in {elapsed_ms:.0f} ms")
print(json.dumps({"holds": len(holds)}))
