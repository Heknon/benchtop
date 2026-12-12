import json
import os
import time

from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)

# TODO: one shard going down should cost only that shard's requests, and only while it is down.
ok = failed = 0
for i in range(500):
    rc.set(f"user:{i}", "active")
    ok += 1
    time.sleep(0.02)

print(json.dumps({"ok": ok, "failed": failed}))
