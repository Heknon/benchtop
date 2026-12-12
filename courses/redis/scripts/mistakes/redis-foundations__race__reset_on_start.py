# expect: fail is 2000, one per sale|never overwritten
# Each worker 'initialises' the counter to 0 when it starts, wiping the sales other workers already counted.
import json
import os
import threading

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

WORKERS = 4
SALES_PER_WORKER = 500
sold_here = [0] * WORKERS


def sell_ticket() -> None:
    # One command: Redis reads, adds and writes with nothing in between.
    r.incr("tickets:sold")


def worker(n: int) -> None:
    r.set("tickets:sold", 0)  # start the counter
    for _ in range(SALES_PER_WORKER):
        sell_ticket()
        sold_here[n] += 1


threads = [threading.Thread(target=worker, args=(n,)) for n in range(WORKERS)]
for t in threads:
    t.start()
for t in threads:
    t.join()

print(json.dumps({"sales": sum(sold_here), "counter": int(r.get("tickets:sold"))}))
