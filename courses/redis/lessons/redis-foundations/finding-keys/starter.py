import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

t0 = time.perf_counter()
# TODO: find every seat hold without blocking the server for everyone else
holds = r.keys("hold:*")
elapsed_ms = (time.perf_counter() - t0) * 1000

print(f"searched {r.dbsize():,} keys in {elapsed_ms:.0f} ms")
print(json.dumps({"holds": len(holds)}))
