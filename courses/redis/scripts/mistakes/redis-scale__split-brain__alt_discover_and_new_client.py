# expect: pass
# valid alternative: finds every server through Sentinel (discover_master, discover_slaves) and, on NOREPLICAS, builds a fresh master_for client instead of disconnecting the pool
import json
import os
import time

import redis
from redis.sentinel import Sentinel

pw = os.environ["REDIS_PASSWORD"]

name = os.environ["SENTINEL_MASTER"]
hosts = [h.rsplit(":", 1) for h in os.environ["SENTINELS"].split(",")]
sentinel = Sentinel([(h, int(p)) for h, p in hosts], sentinel_kwargs={"password": pw}, socket_timeout=0.5)

for host, port in [sentinel.discover_master(name), *sentinel.discover_slaves(name)]:
    node = redis.Redis(host=host, port=port, password=pw)
    node.config_set("min-replicas-to-write", 1)
    node.config_set("min-replicas-max-lag", 2)
    node.close()

r = sentinel.master_for(name, password=pw, socket_timeout=0.5)


def write(key: str) -> bool:
    global r
    give_up = time.time() + 8
    while True:
        try:
            r.set(key, "booked")
            return True
        except (redis.ConnectionError, redis.TimeoutError, redis.ReadOnlyError):
            pass
        except redis.ResponseError as e:
            if "NOREPLICAS" not in str(e):
                raise
            r.close()
            r = sentinel.master_for(name, password=pw, socket_timeout=0.5)  # ask Sentinel again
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
