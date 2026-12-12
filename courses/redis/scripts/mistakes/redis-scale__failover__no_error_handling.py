# expect: fail exited
# connects through Sentinel but does not catch errors, trusting redis-py's built-in retries: the first write during the failover ends the program
import json
import os
import time

import redis
from redis.sentinel import Sentinel

pw = os.environ["REDIS_PASSWORD"]
hosts = [tuple(h.rsplit(":", 1)) for h in os.environ["SENTINELS"].split(",")]
sentinel = Sentinel([(h, int(p)) for h, p in hosts], sentinel_kwargs={"password": pw}, socket_timeout=0.5)
r = sentinel.master_for(os.environ["SENTINEL_MASTER"], password=pw, socket_timeout=0.5)

RETRYABLE = (redis.ConnectionError, redis.TimeoutError, redis.ReadOnlyError)

acked = 0
end = time.time() + 12
i = 0
while time.time() < end:
    r.set(f"order:{i}", "paid")
    acked += 1
    i += 1
    time.sleep(0.02)

print(json.dumps({"acked": acked}))
