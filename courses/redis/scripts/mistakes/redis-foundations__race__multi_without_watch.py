# expect: fail with SET
# Wraps the write in MULTI/EXEC but reads outside it without WATCH, so two workers still write the same value.
import json
import os
import threading

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

WORKERS = 4
SALES_PER_WORKER = 500
sold_here = [0] * WORKERS


def sell_ticket() -> None:
    sold = int(r.get("tickets:sold") or 0)
    pipe = r.pipeline(transaction=True)  # MULTI ... EXEC
    pipe.set("tickets:sold", sold + 1)
    pipe.execute()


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
