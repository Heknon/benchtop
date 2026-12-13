# expect: fail changed in place with HINCRBY
# Sells seats by reading the field, subtracting in Python and writing it back with HSET.
import json
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

EVENTS = {
    1: {"name": "Blue Note Trio", "venue": "Hot Clube", "date": "2026-12-19", "price": 35, "seats": 120},
    2: {"name": "Fado Night", "venue": "Clube de Fado", "date": "2026-12-20", "price": 28, "seats": 60},
    3: {"name": "Late Jazz Session", "venue": "Maus Hábitos", "date": "2026-12-21", "price": 22, "seats": 80},
}

for event_id, event in EVENTS.items():
    r.hset(f"event:{event_id}", mapping=event)       # HSET event:1 name ... venue ... (one command)

# A partial, atomic update: only the seats field changes.
seats = int(r.hget("event:1", "seats")) - 2
r.hset("event:1", "seats", seats)

# A field with its own expiry; the rest of the hash stays.
r.hset("event:1", "promo", "EARLYBIRD")
r.hexpire("event:1", 3600, "promo")

promo_ttl, name_ttl = r.httl("event:1", "promo", "name")
print(r.hgetall("event:1"))
print(json.dumps({"seats": seats, "promo_ttl": promo_ttl, "name_ttl": name_ttl}))
