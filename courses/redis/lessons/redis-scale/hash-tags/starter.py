import json
import os
import random

from redis.cluster import RedisCluster
from redis.exceptions import RedisClusterException, RedisError

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)
rng = random.Random(7)


def cart_keys(user: int) -> tuple[str, str]:
    # TODO: the two keys of one cart must be in the same slot for the transaction below.
    return f"cart:{user}:items", f"cart:{user}:total"


failed = 0
for user in range(1, 301):
    items, total = cart_keys(user)
    sku, price = f"sku-{rng.randrange(40)}", rng.randrange(5, 60)
    tx = rc.pipeline(transaction=True)  # MULTI ... EXEC on the node that owns the slot
    tx.hincrby(items, sku, 1)
    tx.incrby(total, price)
    tx.expire(items, 3600)
    tx.expire(total, 3600)
    try:
        tx.execute()
    except (RedisError, RedisClusterException) as e:
        failed += 1
        if failed == 1:
            print(f"cart {user}: {type(e).__name__}: {e}")

items, total = cart_keys(42)
print(json.dumps({"slots": [rc.keyslot(items), rc.keyslot(total)], "failed": failed}))
