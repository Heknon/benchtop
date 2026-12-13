# expect: pass
# valid alternative: the 200 page reads in one pipeline on site B, and the lag as the median of three probes
import json
import os
import time

import redis

primary = redis.Redis.from_url(os.environ["SITE_A_URL"], decode_responses=True)  # across the WAN
local = redis.Redis.from_url(os.environ["SITE_B_URL"], decode_responses=True)    # in this site

p = local.pipeline(transaction=False)
for i in range(200):
    p.get(f"gig:{i % 40}")
assert all(v is not None for v in p.execute())
for i in range(20):
    primary.incr(f"sold:gig:{i % 4}")

lags = []
for n in range(3):
    marker = f"{time.time()}-{n}"
    primary.set("lag:probe", marker)
    t0 = time.perf_counter()
    while local.get("lag:probe") != marker:
        time.sleep(0.002)
    lags.append((time.perf_counter() - t0) * 1000)

print(json.dumps({"lag_ms": round(sorted(lags)[1])}))
