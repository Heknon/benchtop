# expect: fail failed: 0
# sets the option everywhere, but treats NOREPLICAS as a lost write: drops the booking and moves on instead of retrying it on the new primary
import json
import os
import time

import redis
from redis.sentinel import Sentinel

pw = os.environ["REDIS_PASSWORD"]

for url in [os.environ["REDIS_URL"], *os.environ["REDIS_REPLICA_URLS"].split(",")]:
    node = redis.Redis.from_url(url)
    node.config_set("min-replicas-to-write", 1)
    node.config_set("min-replicas-max-lag", 2)
    node.close()

hosts = [h.rsplit(":", 1) for h in os.environ["SENTINELS"].split(",")]
sentinel = Sentinel([(h, int(p)) for h, p in hosts], sentinel_kwargs={"password": pw}, socket_timeout=0.5)
r = sentinel.master_for(os.environ["SENTINEL_MASTER"], password=pw, socket_timeout=0.5)

RETRYABLE = (redis.ConnectionError, redis.TimeoutError, redis.ReadOnlyError)


def write(key: str) -> bool:
    give_up = time.time() + 8
    while True:
        try:
            r.set(key, "booked")
            return True
        except RETRYABLE:
            pass
        except redis.ResponseError as e:
            if not str(e).startswith("NOREPLICAS"):
                raise
            r.connection_pool.disconnect()
            return False  # refused: this booking is lost
        if time.time() > give_up:
            return False
        time.sleep(0.2)

acked = failed = 0
end = time.time() + 12
i = 0
while time.time() < end:
    if write(f"booking:{i}"):
        acked += 1
    else:
        failed += 1
    i += 1
    time.sleep(0.02)

print(json.dumps({"acked": acked, "failed": failed}))
