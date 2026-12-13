# expect: pass
# valid alternative: after each edit, WAIT for the replica to acknowledge it (bounded), so every read can stay on the replica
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
    primary.wait(1, 2000)  # returns once replica-1 has the edit (or after 2 s)


def view(viewer: int, user: int) -> str | None:
    return replica.get(f"profile:{user}")

for user in range(1, 21):
    edit(user, f"fan {user} v2")
    primary.set(f"shown:{user}", view(user, user) or "")  # the confirmation page the user saw
    for _ in range(10):  # other visitors browsing profiles
        view(rng.randrange(1000, 2000), rng.randrange(50))

print(json.dumps({"edits": 20}))
