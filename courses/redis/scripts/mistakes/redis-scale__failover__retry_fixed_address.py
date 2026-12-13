# expect: fail resumed on the new primary
# retries each write for 8 s, but against REDIS_URL: the retries keep calling the dead primary
import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], socket_timeout=0.5, socket_connect_timeout=0.5)
RETRYABLE = (redis.ConnectionError, redis.TimeoutError, redis.ReadOnlyError)


def write(key: str) -> bool:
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
