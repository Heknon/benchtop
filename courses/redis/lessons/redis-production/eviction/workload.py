"""The lesson's workload: sessions without a TTL, then a cache flood with a TTL."""
import os
import random

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
print("maxmemory-policy:", r.config_get("maxmemory-policy")["maxmemory-policy"])

p = r.pipeline(transaction=False)
for i in range(2000):
    p.set(f"session:{i}", f'{{"user": {i}, "cart": [], "csrf": "{random.getrandbits(64):x}"}}')
p.execute()

page = "x" * 2000
for i in range(12000):  # about 25 MB of pages for an 8 MB server
    p.set(f"cache:page:{i}", page, ex=300)
    if i % 200 == 199:
        p.execute()
p.execute()

left = sum(1 for _ in r.scan_iter("session:*", count=1000))
print(f"sessions left: {left} of 2000")
print("evicted_keys:", r.info("stats")["evicted_keys"])
