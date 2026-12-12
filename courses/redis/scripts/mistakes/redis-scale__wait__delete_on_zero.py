# expect: fail still recorded
# treats WAIT returning 0 as a failed write and rolls the payment back (DEL, DECRBY), losing a payment that was captured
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
    if r.wait(1, 500) >= 1:
        confirmed += 1
    else:
        # not replicated: undo it so nothing half-done stays behind
        r.delete(f"payment:{pid}")
        r.decrby("merchant:total", 25)
        r.set(f"review:{pid}", "rolled back")
        unconfirmed += 1
    time.sleep(0.1)

print(json.dumps({"confirmed": confirmed, "unconfirmed": unconfirmed}))
