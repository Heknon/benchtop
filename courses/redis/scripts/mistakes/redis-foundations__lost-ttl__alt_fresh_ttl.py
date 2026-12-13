# expect: pass
# Alternative: every rewrite gives the page a fresh 300 s lifetime (SET ... EX 300), the usual cache-aside write.
import json
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

CACHE_TTL = 300  # cached event pages live 5 minutes


def load_event(event_id: int) -> dict:
    """The slow database (stands in for a real query)."""
    return {"event": event_id, "name": f"Gig {event_id}", "price": 40}


def update_price(event_id: int, price: int) -> None:
    """A price change: update the cached copy so the page shows it at once."""
    key = f"cache:event:{event_id}"
    raw = r.get(key)
    event = json.loads(raw) if raw else load_event(event_id)
    event["price"] = price
    r.set(key, json.dumps(event), ex=CACHE_TTL)  # the page was just rebuilt: a full lifetime


# Events 0-49 are cached already; event 50 was just added and isn't cached yet.
for event_id in range(51):
    update_price(event_id, 44)

forever = [k for k in r.scan_iter("cache:event:*") if r.ttl(k) == -1]
print(f"{len(forever)} cached events will never expire")
