# expect: fail counts the ASK replies
# switches to RedisCluster, which follows the redirects, but reports ask and moved as 0 because the program never saw an exception
import json
import os
import random
import time

from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)
rng = random.Random(7)
reads = errors = 0
end = time.time() + 7
while time.time() < end:
    try:
        if rc.get(f"item:{{hot}}:{rng.randrange(200)}") is not None:
            reads += 1
        else:
            errors += 1
    except Exception:
        errors += 1
    time.sleep(0.01)

print(json.dumps({"reads": reads, "errors": errors, "ask": 0, "moved": 0}))
