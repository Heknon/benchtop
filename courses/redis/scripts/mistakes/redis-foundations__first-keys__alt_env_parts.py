# expect: pass
# Alternative: builds the client from REDIS_HOST/PORT/PASSWORD and counts with INCRBY 1.
import os

import redis

r = redis.Redis(host=os.environ["REDIS_HOST"], port=int(os.environ["REDIS_PORT"]),
                password=os.environ["REDIS_PASSWORD"], decode_responses=True)

r.set("greeting", "hello, redis")
print(r.get("greeting"))

for _ in range(3):
    r.incrby("visits", 1)

if r.set("owner", "first", nx=True):
    print("claimed owner")
if not r.set("owner", "second", nx=True):
    print("owner already taken by", r.get("owner"))
