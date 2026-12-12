# expect: fail Most reads went to the replica
# sends every read to the primary: always fresh, and the replica carries none of the load
import json
import os
import random
import time

import redis

primary = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
replica = redis.Redis.from_url(os.environ["REDIS_REPLICA_URL"], decode_responses=True)
rng = random.Random(7)


def edit(user: int, name: str) -> None:
    primary.set(f"profile:{user}", name)


def view(viewer: int, user: int) -> str | None:
    return primary.get(f"profile:{user}")

for user in range(1, 21):
    edit(user, f"fan {user} v2")
    primary.set(f"shown:{user}", view(user, user) or "")  # the confirmation page the user saw
    for _ in range(10):  # other visitors browsing profiles
        view(rng.randrange(1000, 2000), rng.randrange(50))

print(json.dumps({"edits": 20}))
