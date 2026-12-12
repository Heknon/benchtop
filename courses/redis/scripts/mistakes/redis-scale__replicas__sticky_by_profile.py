# expect: fail Most reads went to the replica
# makes the recently edited *profile* sticky for every viewer instead of only the editing user, so a large share of all reads go to the primary
import json
import os
import random
import time

import redis

primary = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
replica = redis.Redis.from_url(os.environ["REDIS_REPLICA_URL"], decode_responses=True)
rng = random.Random(7)

STICKY_S = 2.0
last_write: dict[int, float] = {}


def edit(user: int, name: str) -> None:
    primary.set(f"profile:{user}", name)
    last_write[user] = time.monotonic()


def view(viewer: int, user: int) -> str | None:
    fresh = time.monotonic() - last_write.get(user, -1e9) < STICKY_S  # whoever is looking
    return (primary if fresh else replica).get(f"profile:{user}")

for user in range(1, 21):
    edit(user, f"fan {user} v2")
    primary.set(f"shown:{user}", view(user, user) or "")  # the confirmation page the user saw
    for _ in range(10):  # other visitors browsing profiles
        view(rng.randrange(1000, 2000), rng.randrange(50))

print(json.dumps({"edits": 20}))
