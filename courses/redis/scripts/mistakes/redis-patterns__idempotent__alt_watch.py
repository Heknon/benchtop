# expect: pass
# valid alternative: WATCH the request key, then XADD and SET in MULTI/EXEC
import json
import os
import time

import redis

# The order service gives up on Redis after 0.5 s; its callers retry a request that failed.
r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True, socket_timeout=0.5)

# One step on the server: if this request id was seen, return its order; else place it.
PLACE = r.register_script("""
local existing = redis.call('GET', KEYS[1])
if existing then
  return existing
end
local id = redis.call('XADD', KEYS[2], '*', 'request', ARGV[1], 'seat', ARGV[2], 'buyer', ARGV[3])
redis.call('SET', KEYS[1], id, 'EX', 86400)
return id
""")


def place_order(request_id: str, seat: str, buyer: str) -> str:
    """Append the order to `orders`; returns its id. Called again with the same request_id on a retry."""
    key = f"request:{request_id}"
    with r.pipeline() as p:
        while True:
            try:
                p.watch(key)
                existing = p.get(key)
                if existing:
                    p.unwatch()
                    return existing
                p.multi()
                p.xadd("orders", {"request": request_id, "seat": seat, "buyer": buyer})
                p.set(key, "placed", ex=86400)
                return p.execute()[0]
            except redis.WatchError:
                continue


# ---- the traffic (no need to change anything below) ----
placed, retries = 0, 0
for i in range(20):
    request_id = f"req-{i:03d}"  # the caller makes one id per order and reuses it on retries
    for attempt in range(4):
        try:
            order_id = place_order(request_id, f"A{i + 1}", f"fan{i}")
            placed += 1
            break
        except (redis.TimeoutError, redis.ConnectionError) as e:
            retries += 1
            print(f"{request_id}: {type(e).__name__}, retrying")
            time.sleep(0.2)
print(f"orders in the stream: {r.xlen('orders')}")
print(json.dumps({"placed": placed, "retries": retries}))
