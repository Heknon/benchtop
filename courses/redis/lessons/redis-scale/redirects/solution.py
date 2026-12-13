import json
import os
import random
import time

from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)
rng = random.Random(7)


def redirects() -> dict:
    """ASK and MOVED replies the primaries have sent so far (INFO errorstats counts them)."""
    out = {"ASK": 0, "MOVED": 0}
    for stats in rc.info("errorstats", target_nodes=RedisCluster.PRIMARIES).values():
        for kind in out:
            out[kind] += stats.get(f"errorstat_{kind}", {}).get("count", 0)
    return out


before = redirects()
reads = errors = 0
end = time.time() + 7
while time.time() < end:
    try:
        # RedisCluster follows ASK (ASKING, then the command, on the importing node) and
        # MOVED (update the slot map, then retry) by itself.
        if rc.get(f"item:{{hot}}:{rng.randrange(200)}") is not None:
            reads += 1
        else:
            errors += 1
    except Exception:
        errors += 1
    time.sleep(0.01)

after = redirects()
print(json.dumps({"reads": reads, "errors": errors,
                  "ask": after["ASK"] - before["ASK"], "moved": after["MOVED"] - before["MOVED"]}))
