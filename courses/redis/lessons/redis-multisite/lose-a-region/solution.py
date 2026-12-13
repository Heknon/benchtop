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

# Runbook: site B must see the same thing before anyone promotes it.
link = site_b.info("replication")["master_link_status"]
print(f"site A stopped answering after {len(acked)} payments; site B's link to it is {link}")

# Promote site B: it stops following site A and accepts writes.
site_b.replicaof("NO", "ONE")
print("site B role:", site_b.info("replication")["role"])

# What did the promotion lose? Acknowledged by site A, missing on site B.
kept = 0
for start in range(0, len(acked), 500):
    kept += sum(v is not None for v in site_b.mget(acked[start:start + 500]))
lost = len(acked) - kept

print(json.dumps({"acked": len(acked), "kept": kept, "lost": lost}))
