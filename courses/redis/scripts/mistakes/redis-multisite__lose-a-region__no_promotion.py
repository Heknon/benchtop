# expect: fail Site B was promoted
# counts what site B has, correctly, but never promotes it: site B stays a read-only replica of a site that is gone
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

kept = 0
for start in range(0, len(acked), 500):
    kept += sum(v is not None for v in site_b.mget(acked[start:start + 500]))
print(json.dumps({"acked": len(acked), "kept": kept, "lost": len(acked) - kept}))
