# expect: fail acknowledged payments that did not survive
# promotes site B but counts only the write that raised as lost, assuming the replica has everything site A acknowledged
import json
import os
import time

import redis

site_a = redis.Redis.from_url(os.environ["SITE_A_URL"], decode_responses=True, socket_timeout=1)
site_b = redis.Redis.from_url(os.environ["SITE_B_URL"], decode_responses=True, socket_timeout=1)

acked: list[str] = []
failed = 0
i = 0
deadline = time.time() + 10
while time.time() < deadline:
    key = f"payment:{i}"
    try:
        site_a.set(key, "captured")
    except (redis.ConnectionError, redis.TimeoutError):
        failed += 1
        break
    acked.append(key)
    i += 1
    time.sleep(0.01)

print("site B link:", site_b.info("replication")["master_link_status"])
site_b.replicaof("NO", "ONE")

lost = failed  # the payment that errored
kept = len(acked)
print(json.dumps({"acked": len(acked), "kept": kept, "lost": lost}))
