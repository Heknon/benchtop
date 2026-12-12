import json
import os

from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)

# 1. Nightly batch: apply 3,000 page-view increments in one pipeline. Not a transaction:
#    redis-py splits it per node and sends each node its share in one round trip.
VIEWS = [(f"page-{i % 100}", 1 + i % 7) for i in range(3000)]
pipe = rc.pipeline(transaction=False)
for page, n in VIEWS:
    pipe.incrby(f"views:{page}", n)
pipe.execute()

# 2. Reserve stock and record the order atomically, in one script. Every key the script
#    touches is passed in KEYS, and both share the hash tag {sku-7}, so both are in one slot.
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

print(json.dumps({"sold": sold, "page_0": int(rc.get("views:page-0"))}))
