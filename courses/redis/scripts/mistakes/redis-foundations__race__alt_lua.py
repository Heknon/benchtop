# expect: pass
# Alternative: the read-add-write runs as one Lua script, which Redis executes atomically.
import json
import os
import threading

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

WORKERS = 4
SALES_PER_WORKER = 500
sold_here = [0] * WORKERS


SELL = r.register_script("""
local sold = tonumber(redis.call('GET', KEYS[1]) or '0')
redis.call('SET', KEYS[1], sold + 1)
return sold + 1
""")


def sell_ticket() -> None:
    # The script runs inside Redis, with no other command in between.
    SELL(keys=["tickets:sold"])


def worker(n: int) -> None:
    for _ in range(SALES_PER_WORKER):
        sell_ticket()
        sold_here[n] += 1


threads = [threading.Thread(target=worker, args=(n,)) for n in range(WORKERS)]
for t in threads:
    t.start()
for t in threads:
    t.join()

print(json.dumps({"sales": sum(sold_here), "counter": int(r.get("tickets:sold"))}))
