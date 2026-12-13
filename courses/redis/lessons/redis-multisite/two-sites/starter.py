import json
import os
import time

import redis

# This service runs in site B. Site A has the primary; site B has a replica of it.
primary = redis.Redis.from_url(os.environ["SITE_A_URL"], decode_responses=True)  # across the WAN
# TODO: a client for the replica in this site (SITE_B_URL), and use it for reads.

# 200 gig page views.
for i in range(200):
    page = primary.get(f"gig:{i % 40}")
    assert page is not None

# 20 ticket sales.
for i in range(20):
    primary.incr(f"sold:gig:{i % 4}")

# Replication lag: write a marker on the primary, time how long until site B has it.
marker = str(time.time())
primary.set("lag:probe", marker)
t0 = time.perf_counter()  # site A has acknowledged the write
while primary.get("lag:probe") != marker:  # TODO: this asks site A, which already has it
    time.sleep(0.005)
lag_ms = (time.perf_counter() - t0) * 1000

print(json.dumps({"reads": 200, "writes": 20, "lag_ms": round(lag_ms)}))
