# expect: fail round trips
# drops transaction=True but sends each increment on its own (no pipeline): 3,000 round trips
import json
import os

from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)

VIEWS = [(f"page-{i % 100}", 1 + i % 7) for i in range(3000)]
for page, n in VIEWS:
    rc.incrby(f"views:{page}", n)

RESERVE = """
local left = tonumber(redis.call('GET', KEYS[1]) or '0')
if left <= 0 then return 0 end
redis.call('DECR', KEYS[1])
redis.call('RPUSH', KEYS[2], ARGV[1])
return 1
"""
reserve = rc.register_script(RESERVE)
sold = 0
for i in range(50):
    sold += reserve(keys=["stock:{sku-7}", "orders:{sku-7}"], args=[f"order-{i}"])

print(json.dumps({"sold": sold}))
