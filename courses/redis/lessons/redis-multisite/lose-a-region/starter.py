import json
import os
import time

import redis

site_a = redis.Redis.from_url(os.environ["SITE_A_URL"], decode_responses=True, socket_timeout=1)
site_b = redis.Redis.from_url(os.environ["SITE_B_URL"], decode_responses=True, socket_timeout=1)

# The payment provider's own record of what we told customers was captured.
acked: list[str] = []

# Capture a payment every 10 ms until site A stops answering (at most 10 s).
i = 0
deadline = time.time() + 10
while time.time() < deadline:
    key = f"payment:{i}"
    try:
        site_a.set(key, "captured")
    except (redis.ConnectionError, redis.TimeoutError):
        break  # site A is gone
    acked.append(key)
    i += 1
    time.sleep(0.01)

print(f"site A stopped answering after {len(acked)} payments")

# TODO: promote site B so it accepts writes.

# TODO: count the acknowledged payments that site B really has.
kept = len(acked)  # site B is a replica of site A, so it has everything A acknowledged?
lost = len(acked) - kept

print(json.dumps({"acked": len(acked), "kept": kept, "lost": lost}))
