# expect: fail Box office B counted its 300 sales on site B
# avoids the conflict by sending both box offices' increments to site A: correct totals, but office B pays a WAN round trip per sale and stops when the WAN is cut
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
    r = site["site-a"]  # one site owns the counter
    start.wait()
    for _ in range(SALES):
        r.incr("sold:gig:7")


threads = [threading.Thread(target=box_office, args=(s,)) for s in site]
for t in threads:
    t.start()
for t in threads:
    t.join()

time.sleep(1.0)
print(json.dumps({"total_a": int(site["site-a"].get("sold:gig:7") or 0),
                  "total_b": int(site["site-b"].get("sold:gig:7") or 0)}))
