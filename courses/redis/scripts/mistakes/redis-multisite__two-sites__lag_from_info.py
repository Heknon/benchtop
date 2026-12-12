# expect: fail replication lag
# takes the lag from INFO replication's master_last_io_seconds_ago, which counts whole seconds and reads 0 on a link that is 150 ms behind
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

primary.set("lag:probe", str(time.time()))
local.get("lag:probe")
lag_ms = local.info("replication")["master_last_io_seconds_ago"] * 1000

print(json.dumps({"lag_ms": lag_ms}))
