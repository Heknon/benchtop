# expect: fail track
# keeps titles in a dict and refreshes it every 100 reads instead of letting Redis invalidate it
import json
import os
import threading
import time

import redis
from redis.cache import CacheConfig, TrackingMode

URL = os.environ["REDIS_URL"]


def hot_keys_only(command: str, keys: tuple) -> bool:
    # Titles change a few times a year: cache them. Seat counts change many times a second.
    return all(k.endswith(":title") for k in keys)


# The page renderer's client: titles come from its own memory until Redis says they changed.
reader = redis.Redis.from_url(URL, decode_responses=True, client_name="reader")
_titles, _reads = {}, [0]
_get = reader.get


def _cached_get(key):
    if key.endswith(":title"):
        _reads[0] += 1
        if key not in _titles or _reads[0] % 100 == 0:
            _titles[key] = _get(key)
        return _titles[key]
    return _get(key)


reader.get = _cached_get


# ---- the traffic (no need to change anything below) ----
box_office = redis.Redis.from_url(URL, decode_responses=True, client_name="box-office")
stop = threading.Event()


def sell_seats() -> None:  # another service: sells a seat every 5 ms
    while not stop.is_set():
        box_office.decr("event:7:seats_left")
        time.sleep(0.005)


seller = threading.Thread(target=sell_seats)
seller.start()
titles = []
for i in range(400):  # the event page: title and live seat count
    titles.append(reader.get("event:7:title"))
    reader.get("event:7:seats_left")
    if i == 200:
        box_office.set("event:7:title", "Velvet Static (moved to Hall 2)")
        time.sleep(0.05)
    time.sleep(0.001)
stop.set()
seller.join()
print("titles shown:", sorted(set(titles), key=titles.index))
print(json.dumps({"title_after_update": titles[-1], "reads": len(titles)}))
