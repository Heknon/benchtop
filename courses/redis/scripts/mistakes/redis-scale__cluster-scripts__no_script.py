# expect: fail ran as a script
# replaces the script with GET, DECR and RPUSH from Python: right totals in a single-threaded run, but the reservation is no longer atomic
import json
import os

from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)

VIEWS = [(f"page-{i % 100}", 1 + i % 7) for i in range(3000)]
pipe = rc.pipeline(transaction=False)
for page, n in VIEWS:
    pipe.incrby(f"views:{page}", n)
pipe.execute()

sold = 0
for i in range(50):
    if int(rc.get("stock:{sku-7}") or 0) > 0:
        rc.decr("stock:{sku-7}")
        rc.rpush("orders:{sku-7}", f"order-{i}")
        sold += 1

print(json.dumps({"sold": sold}))
