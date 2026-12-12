# expect: pass
# valid alternative: a hand-rolled failover client: a background thread PINGs both sites every 0.5 s and picks the active one; site B is promoted on its first ReadOnlyError
import json
import os
import threading
import time

import redis

kw = {"socket_timeout": 0.3, "socket_connect_timeout": 0.3, "decode_responses": True}
sites = [redis.Redis.from_url(os.environ["SITE_A_URL"], **kw),   # preferred
         redis.Redis.from_url(os.environ["SITE_B_URL"], **kw)]   # fallback
healthy = [True, True]
stop = threading.Event()


def health_checks() -> None:
    while not stop.is_set():
        for n, s in enumerate(sites):
            try:
                healthy[n] = bool(s.ping())
            except redis.RedisError:
                healthy[n] = False
        stop.wait(0.5)


def active() -> redis.Redis:
    for n, s in enumerate(sites):
        if healthy[n]:
            return s
    return sites[0]


threading.Thread(target=health_checks, daemon=True).start()
promoted = False
acked, errors = 0, {}
t0 = time.perf_counter()
i = 0
while time.perf_counter() - t0 < 10:
    for attempt in range(100):
        try:
            active().set(f"order:{i}", "paid")
            acked += 1
            break
        except redis.ReadOnlyError:
            errors["ReadOnlyError"] = errors.get("ReadOnlyError", 0) + 1
            b = sites[1]
            if not promoted and b.info("replication").get("master_link_status") == "down":
                b.replicaof("NO", "ONE")
                promoted = True
        except (redis.ConnectionError, redis.TimeoutError) as e:
            errors[type(e).__name__] = errors.get(type(e).__name__, 0) + 1
            healthy[sites.index(active())] = False  # don't wait for the next check
        time.sleep(0.05)
    i += 1
    time.sleep(0.025)

stop.set()
print(json.dumps({"acked": acked, "errors": errors, "promoted": promoted}))
