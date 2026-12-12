import json
import os
import threading
import time

import redis

SALES = 300  # per box office
site = {
    "site-a": redis.Redis.from_url(os.environ["SITE_A_URL"], decode_responses=True),
    "site-b": redis.Redis.from_url(os.environ["SITE_B_URL"], decode_responses=True),
}
start = threading.Barrier(2)


def box_office(home: str) -> None:
    r = site[home]
    start.wait()
    for _ in range(SALES):
        r.incr("sold:gig:7")  # TODO: both sites write this one key


threads = [threading.Thread(target=box_office, args=(s,)) for s in site]
for t in threads:
    t.start()
for t in threads:
    t.join()

time.sleep(1.0)  # let the last increments cross the WAN (300 ms here)


def total(r: redis.Redis) -> int:
    return int(r.get("sold:gig:7") or 0)  # TODO: read the total your design keeps


print(json.dumps({"sales": 2 * SALES, "total_a": total(site["site-a"]), "total_b": total(site["site-b"])}))
