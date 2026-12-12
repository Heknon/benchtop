# expect: fail CLUSTERDOWN
# fails fast and counts errors, but leaves cluster-require-full-coverage at yes: the healthy shards refuse every key too
import json
import os
import time

from redis.backoff import NoBackoff
from redis.cluster import RedisCluster
from redis.exceptions import RedisClusterException, RedisError
from redis.retry import Retry

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True,
                           socket_timeout=0.5, socket_connect_timeout=0.5, retry=Retry(NoBackoff(), 0))

ok = failed = 0
for i in range(500):
    try:
        rc.set(f"user:{i}", "active")
        ok += 1
    except (RedisError, RedisClusterException):
        failed += 1
    time.sleep(0.02)

print(json.dumps({"ok": ok, "failed": failed}))
