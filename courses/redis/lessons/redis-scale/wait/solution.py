import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

confirmed = unconfirmed = 0
for i in range(60):
    pid = f"pay-{i:03d}"
    r.set(f"payment:{pid}", "captured")
    r.incrby("merchant:total", 25)
    # How many replicas have everything this connection wrote so far, waiting at most 500 ms?
    if r.wait(1, 500) >= 1:
        confirmed += 1
    else:
        # Not on a replica yet. The write is NOT undone: it stays on the primary and may
        # still reach the replica, or be lost if the primary dies first. Flag it; never redo it.
        r.set(f"review:{pid}", "not confirmed on a replica")
        unconfirmed += 1
    time.sleep(0.1)

print(json.dumps({"confirmed": confirmed, "unconfirmed": unconfirmed}))
