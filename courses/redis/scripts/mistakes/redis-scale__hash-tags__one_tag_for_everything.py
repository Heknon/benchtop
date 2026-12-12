# expect: fail Carts are spread
# one hash tag shared by every cart ({cart}): every transaction works, and every cart sits on one shard
import json
import os
import random

from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)
rng = random.Random(7)


def cart_keys(user: int) -> tuple[str, str]:
    return f"{{cart}}:{user}:items", f"{{cart}}:{user}:total"


for user in range(1, 301):
    items, total = cart_keys(user)
    sku, price = f"sku-{rng.randrange(40)}", rng.randrange(5, 60)
    tx = rc.pipeline(transaction=True)
    tx.hincrby(items, sku, 1)
    tx.incrby(total, price)
    tx.expire(items, 3600)
    tx.expire(total, 3600)
    tx.execute()

print(json.dumps({"slots": [rc.keyslot(k) for k in cart_keys(42)]}))
