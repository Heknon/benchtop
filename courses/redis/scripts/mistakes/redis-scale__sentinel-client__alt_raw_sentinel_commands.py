# expect: pass
# valid alternative: asks one Sentinel directly (SENTINEL get-master-addr-by-name, SENTINEL replicas) and connects plain clients to the answers
import json
import os
import random

import redis

pw = os.environ["REDIS_PASSWORD"]
name = os.environ["SENTINEL_MASTER"]
for addr in os.environ["SENTINELS"].split(","):
    host, port = addr.rsplit(":", 1)
    s = redis.Redis(host=host, port=int(port), password=pw, decode_responses=True, socket_timeout=0.5)
    try:
        mhost, mport = s.execute_command("SENTINEL", "get-master-addr-by-name", name)
        replicas = s.execute_command("SENTINEL", "replicas", name)
        break
    except redis.ConnectionError:
        continue

primary = redis.Redis(host=mhost, port=int(mport), password=pw, decode_responses=True)
first = replicas[0] if isinstance(replicas[0], dict) else dict(zip(replicas[0][::2], replicas[0][1::2]))
replica = redis.Redis(host=first["ip"], port=int(first["port"]), password=pw, decode_responses=True)

rng = random.Random(7)
for i in range(300):
    primary.set(f"event:{i}", f"show {i}")
for _ in range(300):
    replica.get(f"event:{rng.randrange(300)}")

print(json.dumps({"primary": f"{mhost}:{mport}", "replicas": len(replicas)}))
