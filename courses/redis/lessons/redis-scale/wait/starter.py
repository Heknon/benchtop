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
    # TODO: wait (at most 500 ms) until a replica has this payment, and handle the case
    # where none has it: flag the payment as `review:<pid>` and count it as unconfirmed.
    confirmed += 1
    time.sleep(0.1)

print(json.dumps({"confirmed": confirmed, "unconfirmed": unconfirmed}))
