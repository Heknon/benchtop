import json
import os
import time

from redis.backoff import NoBackoff
from redis.cluster import RedisCluster
from redis.exceptions import RedisClusterException, RedisError
from redis.retry import Retry

# Fail fast: a request whose shard is down gets an error at once instead of holding up
# the requests behind it while the client retries with backoff.
rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True,
                           socket_timeout=0.5, socket_connect_timeout=0.5, retry=Retry(NoBackoff(), 0))

# Keep serving the slots that are still covered when a shard is lost (the default, yes,
# stops every node from accepting queries until all 16384 slots are served again).
rc.config_set("cluster-require-full-coverage", "no", target_nodes=RedisCluster.ALL_NODES)

ok = failed = 0
for i in range(500):
    try:
        rc.set(f"user:{i}", "active")
        ok += 1
    except (RedisError, RedisClusterException):
        failed += 1  # this user's shard is unavailable right now; the others are not
    time.sleep(0.02)

print(json.dumps({"ok": ok, "failed": failed}))
