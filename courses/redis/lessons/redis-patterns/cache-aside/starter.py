import json
import os

import redis

import eventdb

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)


def get_event(event_id) -> dict:
    # TODO: look in the cache first (`cache:event:<id>`), and only on a miss ask the
    # database and store what it returned, with a TTL, for the next reader.
    return eventdb.fetch_event(event_id)


# The event pages: five visitors browse the ten events, and a bot keeps asking for event 404.
for visitor in range(5):
    for event_id in range(1, 11):
        get_event(event_id)
    get_event(404)

print(json.dumps({"event_7": get_event(7), "event_404": get_event(404)}))
