# expect: fail Writes reached node-
# puts every user under one hash tag ("to keep them together"), so all 1,000 keys land in one slot on one node
import json
import os

from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)

p = rc.pipeline()
for i in range(1000):
    p.set(f"user:{{users}}:{i}", f"fan{i}")
p.execute()

print(json.dumps({"slot": rc.keyslot("user:42")}))
