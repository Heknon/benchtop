# expect: fail at most 10 round trips
# Pipelines each card's five reads but executes one pipeline per event: 40 round trips.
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
    replies = []
    for i in EVENT_IDS:
        pipe = r.pipeline(transaction=False)
        pipe.hgetall(f"event:{i}")
        pipe.get(f"seats:{i}")
        pipe.get(f"price:{i}")
        pipe.zscore("trending", f"event:{i}")
        pipe.sismember(f"favourites:{USER}", f"event:{i}")
        replies.extend(pipe.execute())
    cards = []
    for n in range(len(EVENT_IDS)):
        event, seats, price, score, fav = replies[n * 5:n * 5 + 5]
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
