# expect: fail never waited on the dead one
# catches errors per request and turns full coverage off, but keeps redis-py's default retry policy: each request to the dead shard blocks for seconds
import json
import os
import time

from redis.cluster import RedisCluster
from redis.exceptions import RedisClusterException, RedisError

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)
rc.config_set("cluster-require-full-coverage", "no", target_nodes=RedisCluster.ALL_NODES)

ok = failed = 0
for i in range(500):
    try:
        rc.set(f"user:{i}", "active")
        ok += 1
    except (RedisError, RedisClusterException):
        failed += 1
    time.sleep(0.02)

print(json.dumps({"ok": ok, "failed": failed}))
