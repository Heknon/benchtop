# expect: pass
# valid alternative: turns full coverage off with a plain client on each node of REDIS_CLUSTER_NODES, and fails fast with shorter timeouts
import json
import os
import time

import redis
from redis.cluster import RedisCluster
from redis.exceptions import RedisClusterException, RedisError
from redis.retry import Retry
from redis.backoff import NoBackoff

pw = os.environ["REDIS_PASSWORD"]
for addr in os.environ["REDIS_CLUSTER_NODES"].split(","):
    host, port = addr.rsplit(":", 1)
    node = redis.Redis(host=host, port=int(port), password=pw)
    node.config_set("cluster-require-full-coverage", "no")
    node.close()

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True,
                           socket_timeout=0.3, socket_connect_timeout=0.3, retry=Retry(NoBackoff(), 0))

ok = failed = 0
for i in range(500):
    try:
        rc.set(f"user:{i}", "active")
        ok += 1
    except (RedisError, RedisClusterException):
        failed += 1
    time.sleep(0.02)

print(json.dumps({"ok": ok, "failed": failed}))
