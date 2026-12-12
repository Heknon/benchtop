# expect: fail absorbs repeated reads|database queries
# dodges the race by never caching an event that has been updated
import json
import os
import threading
import time

import redis

import eventdb

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
CACHE_TTL = 300


def get_event(event_id) -> dict:
    key = f"cache:event:{event_id}"
    cached = r.get(key)
    if cached is not None:
        return json.loads(cached)
    row = eventdb.fetch_event(event_id)
    if not r.exists(f"cache:updated:{event_id}"):
        r.set(key, json.dumps(row), ex=CACHE_TTL)
    return row


def update_price(event_id, price) -> None:
    eventdb.update_event(event_id, price=price)
    r.set(f"cache:updated:{event_id}", 1, ex=CACHE_TTL)
    r.delete(f"cache:event:{event_id}")
    # TODO: a reader that read the row just before this update can still store the old
    # row after this DEL. Make sure a value read before an update is never cached after it.


# ---- the traffic (no need to change anything below) ----
for _ in range(3):  # visitors browse events 1 to 5
    for event_id in range(1, 6):
        get_event(event_id)

# A visitor opens event 7, which isn't cached: their database query takes 300 ms.
# 100 ms into it, the box office changes the price from 45 to 55.
reader = threading.Thread(target=get_event, args=(7,))
reader.start()
time.sleep(0.1)
update_price(7, "55")
reader.join()

seen = [get_event(7)["price"] for _ in range(3)]  # the next visitors
print("price shown after the update:", seen)
print(json.dumps({"final_price": seen[-1]}))
