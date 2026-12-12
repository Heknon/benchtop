# expect: pass
# valid alternative: promotes with a raw REPLICAOF NO ONE once the link is down, and counts kept with pipelined EXISTS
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

while site_b.info("replication").get("master_link_status") != "down":
    time.sleep(0.1)
site_b.execute_command("REPLICAOF", "NO", "ONE")

p = site_b.pipeline(transaction=False)
for key in acked:
    p.exists(key)
kept = sum(p.execute())
print(json.dumps({"acked": len(acked), "kept": kept, "lost": len(acked) - kept}))
