# expect: fail declares both of its keys
# passes the orders list in KEYS, but as orders:sku-7 without the {sku-7} tag, so the two keys are in different slots
import json
import os

from redis.cluster import RedisCluster
from redis.exceptions import RedisClusterException, RedisError

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)

VIEWS = [(f"page-{i % 100}", 1 + i % 7) for i in range(3000)]
pipe = rc.pipeline(transaction=False)
for page, n in VIEWS:
    pipe.incrby(f"views:{page}", n)
pipe.execute()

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
    try:
        sold += reserve(keys=["stock:{sku-7}", "orders:sku-7"], args=[f"order-{i}"])
    except (RedisError, RedisClusterException) as e:
        if i == 0:
            print(f"reserve: {type(e).__name__}: {e}")

print(json.dumps({"sold": sold}))
