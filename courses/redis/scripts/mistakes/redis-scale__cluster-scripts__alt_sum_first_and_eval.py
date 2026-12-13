# expect: pass
# valid alternative: sums the views per page in Python, sends 100 INCRBYs in one plain pipeline, and runs the script with EVAL (both keys declared)
import json
import os
from collections import Counter

from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)

VIEWS = [(f"page-{i % 100}", 1 + i % 7) for i in range(3000)]
totals = Counter()
for page, n in VIEWS:
    totals[page] += n
pipe = rc.pipeline(transaction=False)
for page, n in totals.items():
    pipe.incrby(f"views:{page}", n)
pipe.execute()

RESERVE = """
local left = tonumber(redis.call('GET', KEYS[1]) or '0')
if left <= 0 then return 0 end
redis.call('DECR', KEYS[1])
redis.call('RPUSH', KEYS[2], ARGV[1])
return 1
"""
sold = 0
for i in range(50):
    sold += rc.eval(RESERVE, 2, "stock:{sku-7}", "orders:{sku-7}", f"order-{i}")

print(json.dumps({"sold": sold}))
