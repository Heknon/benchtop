import json
import os
import time

import redis

# TODO: REDIS_URL is the primary at the start of the run. Connect through Sentinel instead,
# and retry each write (same order id) through the failover.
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
