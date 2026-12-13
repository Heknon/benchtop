# expect: pass
# valid alternative: SET, INCRBY and WAIT 1 500 sent together in one pipeline (one connection, one round trip), flag on a reply below 1
import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

confirmed = unconfirmed = 0
for i in range(60):
    pid = f"pay-{i:03d}"
    p = r.pipeline(transaction=False)
    p.set(f"payment:{pid}", "captured")
    p.incrby("merchant:total", 25)
    p.execute_command("WAIT", 1, 500)
    acks = p.execute()[2]
    if acks >= 1:
        confirmed += 1
    else:
        r.set(f"review:{pid}", "not confirmed on a replica")
        unconfirmed += 1
    time.sleep(0.1)

print(json.dumps({"confirmed": confirmed, "unconfirmed": unconfirmed}))
