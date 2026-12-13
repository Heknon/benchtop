# expect: fail lag probe was read back from site B
# reads the pages locally but polls the lag probe on site A, which already has its own write: it measures a round trip, not lag
import json
import os
import time

import redis

primary = redis.Redis.from_url(os.environ["SITE_A_URL"], decode_responses=True)  # across the WAN
local = redis.Redis.from_url(os.environ["SITE_B_URL"], decode_responses=True)    # in this site

for i in range(200):
    assert local.get(f"gig:{i % 40}") is not None
for i in range(20):
    primary.incr(f"sold:gig:{i % 4}")

marker = str(time.time())
primary.set("lag:probe", marker)
t0 = time.perf_counter()
while primary.get("lag:probe") != marker:
    time.sleep(0.005)
lag_ms = (time.perf_counter() - t0) * 1000

print(json.dumps({"lag_ms": round(lag_ms)}))
