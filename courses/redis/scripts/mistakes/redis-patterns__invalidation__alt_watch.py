# expect: pass
# valid alternative: WATCH the version key, compare in Python, SET in MULTI/EXEC
import json
import os
import threading
import time

import redis

import eventdb

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
CACHE_TTL = 300

# Store a row only if no newer version has been announced since it was read.
FILL = r.register_script("""
local newest = tonumber(redis.call('GET', KEYS[2]) or '0')
if tonumber(ARGV[2]) < newest then
  return 0
end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[3])
return 1
""")


def get_event(event_id) -> dict:
    key = f"cache:event:{event_id}"
    cached = r.get(key)
    if cached is not None:
        return json.loads(cached)
    row = eventdb.fetch_event(event_id)
    with r.pipeline() as p:
        try:
            p.watch(f"cache:version:{event_id}")
            newest = int(p.get(f"cache:version:{event_id}") or 0)
            if int(row.get("version", 0)) >= newest:
                p.multi()
                p.set(key, json.dumps(row), ex=CACHE_TTL)
                p.execute()
        except redis.WatchError:
            pass  # a newer version was announced meanwhile: don't cache what we read
    return row


def update_price(event_id, price) -> None:
    version = eventdb.update_event(event_id, price=price)
    # Announce the new version first, so a reader still holding the old row can't store it.
    r.set(f"cache:version:{event_id}", version, ex=CACHE_TTL * 2)
    r.delete(f"cache:event:{event_id}")


# ---- the traffic (no need to change anything below) ----
for _ in range(3):  # visitors browse events 1 to 5
    for event_id in range(1, 6):
        get_event(event_id)

# A visitor opens event 7, which isn't cached: their database query takes 300 ms.
# 100 ms into it, the box office changes the price from 45 to 55.
reader = threading.Thread(target=get_event, args=(7,))
reader.start()
time.sleep(0.1)
update_price(7, "55")
reader.join()

seen = [get_event(7)["price"] for _ in range(3)]  # the next visitors
print("price shown after the update:", seen)
print(json.dumps({"final_price": seen[-1]}))
