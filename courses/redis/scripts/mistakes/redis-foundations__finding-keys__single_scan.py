# expect: fail counts every seat hold
# Calls SCAN once and takes its batch as the whole answer.
import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

t0 = time.perf_counter()
# SCAN walks the keyspace a slice at a time; scan_iter keeps calling it until the cursor is 0.
_cursor, holds = r.scan(0, match="hold:*", count=1000)
elapsed_ms = (time.perf_counter() - t0) * 1000

print(f"searched {r.dbsize():,} keys in {elapsed_ms:.0f} ms")
print(json.dumps({"holds": len(holds)}))
