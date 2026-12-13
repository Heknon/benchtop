# expect: fail as text, not bytes
# Forgets decode_responses=True, so the greeting is printed as b'hello, redis'.
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"])

r.set("greeting", "hello, redis")
print(r.get("greeting"))

for _ in range(3):
    r.incr("visits")

print("first claim:", r.set("owner", "first", nx=True))
print("second claim:", r.set("owner", "second", nx=True))
