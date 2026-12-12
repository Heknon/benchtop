import json
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

EVENTS = {
    1: {"name": "Blue Note Trio", "venue": "Hot Clube", "date": "2026-12-19", "price": 35, "seats": 120},
    2: {"name": "Fado Night", "venue": "Clube de Fado", "date": "2026-12-20", "price": 28, "seats": 60},
    3: {"name": "Late Jazz Session", "venue": "Maus Hábitos", "date": "2026-12-21", "price": 22, "seats": 80},
}

# TODO: store each event as a hash at event:<id>, one field per attribute
for event_id, event in EVENTS.items():
    r.set(f"event:{event_id}", json.dumps(event))

# TODO: two tickets for event 1 were sold: take 2 off its seats, without rewriting the event
# TODO: event 1 gets a promo code field, "promo" = "EARLYBIRD", valid for one hour;
#       the event itself must not expire

print(json.dumps({"seats": None, "promo_ttl": None, "name_ttl": None}))
