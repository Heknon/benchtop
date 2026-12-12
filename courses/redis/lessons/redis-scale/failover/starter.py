import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], socket_timeout=0.5)

acked = 0
end = time.time() + 12
i = 0
while time.time() < end:
    r.set(f"order:{i}", "paid")
    acked += 1
    i += 1
    time.sleep(0.02)

print(json.dumps({"acked": acked}))
