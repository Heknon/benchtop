import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

r.set("greeting", "hello, redis")
print(r.get("greeting"))

for _ in range(3):
    r.incr("visits")

print("first claim:", r.set("owner", "first", nx=True))
print("second claim:", r.set("owner", "second", nx=True))
