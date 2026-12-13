import json
import os
import time

import redis
from redis.sentinel import Sentinel

pw = os.environ["REDIS_PASSWORD"]

# TODO: make every server refuse writes it cannot replicate (min-replicas-to-write), and
# handle the refusal below. REDIS_URL and REDIS_REPLICA_URLS reach each server directly.

hosts = [h.rsplit(":", 1) for h in os.environ["SENTINELS"].split(",")]
sentinel = Sentinel([(h, int(p)) for h, p in hosts], sentinel_kwargs={"password": pw}, socket_timeout=0.5)
r = sentinel.master_for(os.environ["SENTINEL_MASTER"], password=pw, socket_timeout=0.5)

RETRYABLE = (redis.ConnectionError, redis.TimeoutError, redis.ReadOnlyError)


def write(key: str) -> bool:
    """The writer from "Surviving a failover": retry through a failover for up to 8 s."""
    give_up = time.time() + 8
    while True:
        try:
            r.set(key, "booked")
            return True
        except RETRYABLE:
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
