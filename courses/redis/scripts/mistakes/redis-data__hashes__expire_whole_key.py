# expect: fail don't expire|expiry of its own
# Gives the promo its hour with EXPIRE on the key, which takes the whole event with it.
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
seats = r.hincrby("event:1", "seats", -2)

# A field with its own expiry; the rest of the hash stays.
r.hset("event:1", "promo", "EARLYBIRD")
r.expire("event:1", 3600)

promo_ttl = name_ttl = r.ttl("event:1")
print(r.hgetall("event:1"))
print(json.dumps({"seats": seats, "promo_ttl": promo_ttl, "name_ttl": name_ttl}))
