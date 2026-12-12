# expect: fail timeout 0|wait forever
# WAIT 1 0: waits for the replica with no timeout, so payments block until the link is back and none is flagged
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
    if r.wait(1, 0) >= 1:  # until a replica has it
        confirmed += 1
    else:
        r.set(f"review:{pid}", "not confirmed on a replica")
        unconfirmed += 1
    time.sleep(0.1)

print(json.dumps({"confirmed": confirmed, "unconfirmed": unconfirmed}))
