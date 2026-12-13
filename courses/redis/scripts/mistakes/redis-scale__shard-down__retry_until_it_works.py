# expect: fail never waited on the dead one
# fails fast, but retries each failed user until it is stored: every request behind it waits for node-5 to take over
import json
import os
import time

from redis.backoff import NoBackoff
from redis.cluster import RedisCluster
from redis.exceptions import RedisClusterException, RedisError
from redis.retry import Retry

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True,
                           socket_timeout=0.5, socket_connect_timeout=0.5, retry=Retry(NoBackoff(), 0))
rc.config_set("cluster-require-full-coverage", "no", target_nodes=RedisCluster.ALL_NODES)

ok = failed = 0
for i in range(500):
    while True:
        try:
            rc.set(f"user:{i}", "active")
            ok += 1
            break
        except (RedisError, RedisClusterException):
            time.sleep(0.1)  # don't lose the user: try again
    time.sleep(0.02)

print(json.dumps({"ok": ok, "failed": failed}))
