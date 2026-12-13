import json
import os
import random

import redis

# TODO: ask the Sentinels (SENTINELS, SENTINEL_MASTER) where the primary and the replicas are,
# instead of using one fixed address for everything.
primary = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
replica = primary

rng = random.Random(7)
for i in range(300):
    primary.set(f"event:{i}", f"show {i}")
for _ in range(300):
    replica.get(f"event:{rng.randrange(300)}")

print(json.dumps({"primary": os.environ["REDIS_HOST"] + ":" + os.environ["REDIS_PORT"], "replicas": 0}))
