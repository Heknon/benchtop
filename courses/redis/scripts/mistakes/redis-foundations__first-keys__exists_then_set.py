# expect: fail not an atomic claim
# Claims `owner` by checking EXISTS and then SETting (check-then-act, two commands) instead of SET NX.
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

r.set("greeting", "hello, redis")
print(r.get("greeting"))

for _ in range(3):
    r.incr("visits")


def claim(value: str) -> bool:
    if r.exists("owner"):
        return False
    r.set("owner", value)
    return True


print("first claim:", claim("first"))
print("second claim:", claim("second"))
