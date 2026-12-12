# expect: pass
# Alternative: multi-key commands (MGET, ZMSCORE, SMISMEMBER) plus one pipeline for the 40 HGETALLs.
import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

EVENT_IDS = range(40)
USER = "ana"


def render_home() -> dict:
    """The home page: 40 event cards, each with details, seats, price, trend score and a heart."""
    # Queue every read, send them together, read all the replies: one round trip.
    ids = list(EVENT_IDS)
    seats = r.mget([f"seats:{i}" for i in ids])
    prices = r.mget([f"price:{i}" for i in ids])
    scores = r.zmscore("trending", [f"event:{i}" for i in ids])
    favs = r.smismember(f"favourites:{USER}", [f"event:{i}" for i in ids])
    pipe = r.pipeline(transaction=False)
    for i in ids:
        pipe.hgetall(f"event:{i}")
    events = pipe.execute()
    cards = []
    for n in range(len(ids)):
        event, seats_n, price, score, fav = events[n], seats[n], prices[n], scores[n], favs[n]
        seats_n = seats_n
        cards.append({"name": event["name"], "seats": int(seats_n), "price": int(price), "score": score, "fav": bool(fav)})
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
