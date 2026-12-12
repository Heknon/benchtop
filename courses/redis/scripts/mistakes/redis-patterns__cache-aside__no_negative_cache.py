# expect: fail once per event
# only caches events that exist, so every request for event 404 reaches the database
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
    if row:
        r.set(key, json.dumps(row), ex=CACHE_TTL)
    return row


# The event pages: five visitors browse the ten events, and a bot keeps asking for event 404.
for visitor in range(5):
    for event_id in range(1, 11):
        get_event(event_id)
    get_event(404)

print(json.dumps({"event_7": get_event(7), "event_404": get_event(404)}))
