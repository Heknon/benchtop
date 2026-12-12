# expect: pass
# valid alternative: one SET per key through RedisCluster, and the slot asked from the server with CLUSTER KEYSLOT
import json
import os

from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)

for i in range(1000):
    rc.set(f"user:{i}", f"fan{i}")

print(json.dumps({"slot": int(rc.cluster_keyslot("user:42"))}))
