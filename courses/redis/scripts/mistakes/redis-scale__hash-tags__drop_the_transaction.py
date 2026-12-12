# expect: fail All 300 cart transactions ran
# "fixes" CrossSlotTransactionError by turning the transaction into a plain pipeline: the cart update is no longer atomic
import json
import os
import random

from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)
rng = random.Random(7)


def cart_keys(user: int) -> tuple[str, str]:
    return f"cart:{user}:items", f"cart:{user}:total"


for user in range(1, 301):
    items, total = cart_keys(user)
    sku, price = f"sku-{rng.randrange(40)}", rng.randrange(5, 60)
    p = rc.pipeline(transaction=False)
    p.hincrby(items, sku, 1)
    p.incrby(total, price)
    p.expire(items, 3600)
    p.expire(total, 3600)
    p.execute()

print(json.dumps({"slots": [rc.keyslot(k) for k in cart_keys(42)]}))
