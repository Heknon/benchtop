import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

EVENT_IDS = range(40)
USER = "ana"


def render_home() -> dict:
    """The home page: 40 event cards, each with details, seats, price, trend score and a heart."""
    cards = []
    # TODO: every call below waits for its own round trip
    for i in EVENT_IDS:
        event = r.hgetall(f"event:{i}")
        seats = r.get(f"seats:{i}")
        price = r.get(f"price:{i}")
        score = r.zscore("trending", f"event:{i}")
        fav = r.sismember(f"favourites:{USER}", f"event:{i}")
        cards.append({"name": event["name"], "seats": int(seats), "price": int(price), "score": score, "fav": bool(fav)})
    return {"cards": cards}


t0 = time.perf_counter()
page = render_home()
ms = (time.perf_counter() - t0) * 1000
print(f"rendered {len(page['cards'])} cards in {ms:.0f} ms")
print(json.dumps({
    "events": len(page["cards"]),
    "seats": sum(c["seats"] for c in page["cards"]),
    "favourites": sum(c["fav"] for c in page["cards"]),
}))
