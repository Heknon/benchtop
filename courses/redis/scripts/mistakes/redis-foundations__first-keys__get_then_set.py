# expect: fail counted with INCR
# Counts visits by reading the value, adding one in Python and writing it back (GET then SET) instead of INCR.
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

r.set("greeting", "hello, redis")
print(r.get("greeting"))

for _ in range(3):
    visits = int(r.get("visits") or 0)
    r.set("visits", visits + 1)

print("first claim:", r.set("owner", "first", nx=True))
print("second claim:", r.set("owner", "second", nx=True))
