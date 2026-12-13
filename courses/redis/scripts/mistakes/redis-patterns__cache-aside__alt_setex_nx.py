# expect: pass
# valid alternative: SET NX with a millisecond TTL, so a concurrent fill is not overwritten
import json
import os

import redis

import eventdb

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
CACHE_TTL = 300   # seconds an event page may be out of date
MISSING_TTL = 30  # a missing event is cached too, for less time


def get_event(event_id) -> dict:
    key = f"cache:event:{event_id}"
    cached = r.get(key)
    if cached is not None:
        return json.loads(cached)
    row = eventdb.fetch_event(event_id)
    r.set(key, json.dumps(row, sort_keys=True), px=(CACHE_TTL if row else MISSING_TTL) * 1000, nx=True)
    return row


# The event pages: five visitors browse the ten events, and a bot keeps asking for event 404.
for visitor in range(5):
    for event_id in range(1, 11):
        get_event(event_id)
    get_event(404)

print(json.dumps({"event_7": get_event(7), "event_404": get_event(404)}))
