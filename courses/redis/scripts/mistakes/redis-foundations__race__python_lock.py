# expect: fail with SET
# Guards GET and SET with a threading.Lock: correct inside this one process, lost updates as soon as a second process sells.
import json
import os
import threading

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

WORKERS = 4
lock = threading.Lock()
SALES_PER_WORKER = 500
sold_here = [0] * WORKERS


def sell_ticket() -> None:
    with lock:
        sold = int(r.get("tickets:sold") or 0)
        r.set("tickets:sold", sold + 1)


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
