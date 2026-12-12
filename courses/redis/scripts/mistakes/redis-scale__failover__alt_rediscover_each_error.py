# expect: pass
# valid alternative: re-asks Sentinel for the primary on every error and retries the same order with a fresh client, up to a deadline
import json
import os
import time

import redis
from redis.sentinel import Sentinel

pw = os.environ["REDIS_PASSWORD"]
name = os.environ["SENTINEL_MASTER"]
hosts = [tuple(h.rsplit(":", 1)) for h in os.environ["SENTINELS"].split(",")]
sentinel = Sentinel([(h, int(p)) for h, p in hosts], sentinel_kwargs={"password": pw}, socket_timeout=0.5)


def connect() -> redis.Redis:
    host, port = sentinel.discover_master(name)
    return redis.Redis(host=host, port=port, password=pw, socket_timeout=0.5, socket_connect_timeout=0.5)


r = connect()
acked = failed = 0
end = time.time() + 12
i = 0
while time.time() < end:
    give_up = time.time() + 8
    while True:
        try:
            r.set(f"order:{i}", "paid")
            acked += 1
            break
        except (redis.ConnectionError, redis.TimeoutError, redis.ReadOnlyError):
            if time.time() > give_up:
                failed += 1
                break
            time.sleep(0.25)
            try:
                r = connect()  # who is the primary now?
            except Exception:  # noqa: BLE001  (no Sentinel agrees yet)
                pass
    i += 1
    time.sleep(0.02)

print(json.dumps({"acked": acked, "failed": failed}))
