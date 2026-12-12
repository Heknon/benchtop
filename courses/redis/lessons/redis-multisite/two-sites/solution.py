import json
import os
import time

import redis

# This service runs in site B. Site A has the primary; site B has a replica of it.
primary = redis.Redis.from_url(os.environ["SITE_A_URL"], decode_responses=True)  # across the WAN
local = redis.Redis.from_url(os.environ["SITE_B_URL"], decode_responses=True)    # in this site

# 200 gig page views: reads, served by the replica in this site.
for i in range(200):
    page = local.get(f"gig:{i % 40}")
    assert page is not None

# 20 ticket sales: writes, which only the primary accepts.
for i in range(20):
    primary.incr(f"sold:gig:{i % 4}")

# Replication lag: write a marker on the primary, time how long until the replica has it.
marker = str(time.time())
primary.set("lag:probe", marker)
t0 = time.perf_counter()  # site A has acknowledged the write
while local.get("lag:probe") != marker:
    time.sleep(0.005)
lag_ms = (time.perf_counter() - t0) * 1000

print(json.dumps({"reads": 200, "writes": 20, "lag_ms": round(lag_ms)}))
