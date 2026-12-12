# expect: pass
# valid alternative: HSCAN in batches of 1000 from Python, each batch written back with one HSET mapping
import json
import os
import threading
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# One short step: update the fields one HSCAN call returns, and say where to continue.
STEP = r.register_script("""
local res = redis.call('HSCAN', KEYS[1], ARGV[1], 'COUNT', ARGV[2])
local kv = res[2]
for i = 1, #kv, 2 do
  redis.call('HSET', KEYS[1], kv[i], math.floor(tonumber(kv[i + 1]) * 11 / 10))
end
return res[1]
""")


def raise_prices() -> None:
    """Every price in `prices:gig-7` goes up by 10%."""
    cursor = 0
    while True:
        cursor, batch = r.hscan("prices:gig-7", cursor, count=1000)
        if batch:
            r.hset("prices:gig-7", mapping={f: int(v) * 11 // 10 for f, v in batch.items()})
        if cursor == 0:
            break


# ---- the traffic (no need to change anything below) ----
web = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True, client_name="web")
stop, busy, slowest = threading.Event(), [], [0.0]


def page_views() -> None:  # the web site keeps serving pages while the job runs
    while not stop.is_set():
        t = time.perf_counter()
        try:
            web.get("event:7:title")
        except redis.ResponseError as e:
            busy.append(str(e)[:60])
        slowest[0] = max(slowest[0], time.perf_counter() - t)
        time.sleep(0.005)


viewer = threading.Thread(target=page_views)
viewer.start()
time.sleep(0.2)
t0 = time.perf_counter()
raise_prices()
took = time.perf_counter() - t0
time.sleep(0.2)
stop.set()
viewer.join()
values = r.hvals("prices:gig-7")
print(f"update took {took:.2f} s; slowest page read {slowest[0] * 1000:.0f} ms; BUSY replies: {len(busy)}" + (f" ({busy[0]})" if busy else ""))
print(json.dumps({"updated": values.count("4400"), "fields": len(values), "busy": len(busy)}))
