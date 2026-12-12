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


def write(key: str) -> bool:
    """Try one write for up to 8 seconds: long enough to outlast a failover."""
    give_up = time.time() + 8
    while True:
        try:
            r.set(key, "paid")
            return True
        except RETRYABLE:
            if time.time() > give_up:
                return False
            time.sleep(0.2)


acked = failed = 0
end = time.time() + 12
i = 0
while time.time() < end:
    if write(f"order:{i}"):
        acked += 1
    else:
        failed += 1
    i += 1
    time.sleep(0.02)

print(json.dumps({"acked": acked, "failed": failed}))
