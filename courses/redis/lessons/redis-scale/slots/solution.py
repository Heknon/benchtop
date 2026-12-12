import json
import os

from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)

p = rc.pipeline()  # split per node by the client
for i in range(1000):
    p.set(f"user:{i}", f"fan{i}")
p.execute()

per_node = {f"{n.host}:{n.port}": rc.dbsize(target_nodes=n) for n in rc.get_primaries()}
print(json.dumps({"slot": rc.keyslot("user:42"), "per_node": per_node}))
