# expect: fail counts every sale in both sites
# one key per site, but reads the total right after the last INCR, before the other site's key has crossed the WAN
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
        r.incr(f"sold:gig:7:{home}")


threads = [threading.Thread(target=box_office, args=(s,)) for s in site]
for t in threads:
    t.start()
for t in threads:
    t.join()



def total(r: redis.Redis) -> int:
    return sum(int(v or 0) for v in r.mget("sold:gig:7:site-a", "sold:gig:7:site-b"))


print(json.dumps({"total_a": total(site["site-a"]), "total_b": total(site["site-b"])}))
