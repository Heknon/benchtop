# expect: fail counts each payment once
# treats WAIT returning 0 as a failed write and runs the payment again: the total counts it twice
import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

confirmed = unconfirmed = 0
for i in range(60):
    pid = f"pay-{i:03d}"
    for attempt in range(2):
        r.set(f"payment:{pid}", "captured")
        r.incrby("merchant:total", 25)
        if r.wait(1, 500) >= 1:
            confirmed += 1
            break
    else:
        r.set(f"review:{pid}", "not confirmed on a replica")
        unconfirmed += 1
    time.sleep(0.1)

print(json.dumps({"confirmed": confirmed, "unconfirmed": unconfirmed}))
