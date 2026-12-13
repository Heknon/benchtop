import json
import os

from redis.cluster import RedisCluster
from redis.exceptions import RedisClusterException, RedisError

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)

# 1. Nightly batch: apply 3,000 page-view increments in one go.
VIEWS = [(f"page-{i % 100}", 1 + i % 7) for i in range(3000)]
try:
    pipe = rc.pipeline(transaction=True)  # TODO: does this work across slots?
    for page, n in VIEWS:
        pipe.incrby(f"views:{page}", n)
    pipe.execute()
except (RedisError, RedisClusterException) as e:
    print(f"batch: {type(e).__name__}: {e}")

# 2. Reserve stock and record the order atomically. Written for a single Redis.
# TODO: make it work in the cluster; the orders list is `orders:{sku-7}`.
RESERVE = """
local left = tonumber(redis.call('GET', KEYS[1]) or '0')
if left <= 0 then return 0 end
redis.call('DECR', KEYS[1])
redis.call('RPUSH', 'orders:sku-7', ARGV[1])
return 1
"""
reserve = rc.register_script(RESERVE)
sold = 0
for i in range(50):
    try:
        sold += reserve(keys=["stock:{sku-7}"], args=[f"order-{i}"])
    except (RedisError, RedisClusterException) as e:
        if i == 0:
            print(f"reserve: {type(e).__name__}: {e}")

print(json.dumps({"sold": sold}))
