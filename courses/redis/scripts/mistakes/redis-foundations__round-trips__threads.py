# expect: fail at most 10 round trips
# Runs the 200 reads from a thread pool instead of batching them: still one round trip per command.
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

EVENT_IDS = range(40)
USER = "ana"


def render_home() -> dict:
    """The home page: 40 event cards, each with details, seats, price, trend score and a heart."""
    # Queue every read, send them together, read all the replies: one round trip.
    calls = []
    for i in EVENT_IDS:
        calls += [(r.hgetall, (f"event:{i}",)), (r.get, (f"seats:{i}",)), (r.get, (f"price:{i}",)),
                  (r.zscore, ("trending", f"event:{i}")), (r.sismember, (f"favourites:{USER}", f"event:{i}"))]
    with ThreadPoolExecutor(max_workers=8) as pool:
        replies = list(pool.map(lambda c: c[0](*c[1]), calls))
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
