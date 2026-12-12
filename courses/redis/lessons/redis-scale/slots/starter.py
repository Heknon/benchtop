import json
import os

import redis

# One node of the cluster. A plain client talks to this node only.
r = redis.Redis.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)

for i in range(1000):
    r.set(f"user:{i}", f"fan{i}")

print(json.dumps({"slot": None}))
