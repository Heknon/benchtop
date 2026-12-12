# expect: fail took more than 5 ms
# Uses SCAN but with COUNT 200000, so a single SCAN walks the whole keyspace in one long command.
import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

t0 = time.perf_counter()
# SCAN walks the keyspace a slice at a time; scan_iter keeps calling it until the cursor is 0.
holds = set(r.scan_iter(match="hold:*", count=200_000))
elapsed_ms = (time.perf_counter() - t0) * 1000

print(f"searched {r.dbsize():,} keys in {elapsed_ms:.0f} ms")
print(json.dumps({"holds": len(holds)}))
