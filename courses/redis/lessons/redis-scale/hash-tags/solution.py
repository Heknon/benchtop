import json
import os
import random

from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)
rng = random.Random(7)


def cart_keys(user: int) -> tuple[str, str]:
    # The part in braces is the hash tag: only "user:<id>" is hashed, so a user's two
    # keys share a slot, while different users still spread over every shard.
    return f"cart:{{user:{user}}}:items", f"cart:{{user:{user}}}:total"


for user in range(1, 301):
    items, total = cart_keys(user)
    sku, price = f"sku-{rng.randrange(40)}", rng.randrange(5, 60)
    tx = rc.pipeline(transaction=True)  # MULTI ... EXEC on the node that owns the slot
    tx.hincrby(items, sku, 1)
    tx.incrby(total, price)
    tx.expire(items, 3600)
    tx.expire(total, 3600)
    tx.execute()

items, total = cart_keys(42)
print(json.dumps({"slots": [rc.keyslot(items), rc.keyslot(total)]}))
