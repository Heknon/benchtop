# expect: fail health-checked site B
# fails over by hand: a plain client for site A, switched to site B after a few connection errors, with no health checks, so site B is only tried once it is needed
import json
import os
import time

import redis

kw = {"socket_timeout": 0.3, "socket_connect_timeout": 0.3, "decode_responses": True}
site_a = redis.Redis.from_url(os.environ["SITE_A_URL"], **kw)
site_b = redis.Redis.from_url(os.environ["SITE_B_URL"], **kw)
client = site_a
promoted = False
strikes = 0

acked, errors = 0, {}
t0 = time.perf_counter()
i = 0
while time.perf_counter() - t0 < 10:
    for attempt in range(100):
        try:
            client.set(f"order:{i}", "paid")
            acked += 1
            strikes = 0
            break
        except redis.ReadOnlyError:
            errors["ReadOnlyError"] = errors.get("ReadOnlyError", 0) + 1
            if not promoted and site_b.info("replication").get("master_link_status") == "down":
                site_b.replicaof("NO", "ONE")
                promoted = True
        except (redis.ConnectionError, redis.TimeoutError) as e:
            errors[type(e).__name__] = errors.get(type(e).__name__, 0) + 1
            strikes += 1
            if strikes >= 3:
                client = site_b  # site A looks dead
        time.sleep(0.05)
    i += 1
    time.sleep(0.025)

print(json.dumps({"acked": acked, "errors": errors}))
