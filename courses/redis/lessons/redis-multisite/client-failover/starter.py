import json
import os
import time

import redis

# TODO: one MultiDBClient over both sites (site A preferred, site B as the fallback),
# and a step that promotes site B when it refuses writes.
client = redis.Redis.from_url(os.environ["SITE_A_URL"], decode_responses=True,
                              socket_timeout=0.3, socket_connect_timeout=0.3)

acked, errors = 0, {}
t0 = time.perf_counter()
i = 0
while time.perf_counter() - t0 < 10:  # an order every 25 ms for 10 s
    for attempt in range(100):  # retry the same order id for up to ~5 s
        try:
            client.set(f"order:{i}", "paid")
            acked += 1
            break
        except (redis.ConnectionError, redis.TimeoutError, redis.ReadOnlyError) as e:
            errors[type(e).__name__] = errors.get(type(e).__name__, 0) + 1
        time.sleep(0.05)
    i += 1
    time.sleep(0.025)

client.close()
print(json.dumps({"acked": acked, "errors": errors}))
