# expect: pass
# valid alternative: one key per site, and instead of a fixed sleep, polls both sites until each sees the other office's final count
import json
import os
import threading
import time

import redis

SALES = 300
site = {
    "site-a": redis.Redis.from_url(os.environ["SITE_A_URL"], decode_responses=True),
    "site-b": redis.Redis.from_url(os.environ["SITE_B_URL"], decode_responses=True),
}
start = threading.Barrier(2)

KEYS = ["sold:gig:7:site-a", "sold:gig:7:site-b"]
final: dict[str, int] = {}


def box_office(home: str) -> None:
    r = site[home]
    start.wait()
    n = 0
    for _ in range(SALES):
        n = r.incr(f"sold:gig:7:{home}")
    final[home] = n


threads = [threading.Thread(target=box_office, args=(s,)) for s in site]
for t in threads:
    t.start()
for t in threads:
    t.join()

want = [final["site-a"], final["site-b"]]
deadline = time.time() + 5
while time.time() < deadline:
    if all([int(v or 0) for v in r.mget(KEYS)] == want for r in site.values()):
        break
    time.sleep(0.05)


def total(r: redis.Redis) -> int:
    return sum(int(v or 0) for v in r.mget(KEYS))


print(json.dumps({"total_a": total(site["site-a"]), "total_b": total(site["site-b"])}))
