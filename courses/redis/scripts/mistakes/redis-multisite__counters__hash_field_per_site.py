# expect: fail counts every sale in both sites
# one hash with a field per site: looks like a key per site, but the whole hash is copied and the last copy wins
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


def box_office(home: str) -> None:
    r = site[home]
    start.wait()
    for _ in range(SALES):
        r.hincrby("sold:gig:7", home, 1)


threads = [threading.Thread(target=box_office, args=(s,)) for s in site]
for t in threads:
    t.start()
for t in threads:
    t.join()

time.sleep(1.0)


def total(r: redis.Redis) -> int:
    return sum(int(v) for v in r.hgetall("sold:gig:7").values())


print(json.dumps({"total_a": total(site["site-a"]), "total_b": total(site["site-b"])}))
