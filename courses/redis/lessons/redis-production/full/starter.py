import json
import os
import random

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
rng = random.Random(7)
stats = {"served": 0, "logins_ok": 0, "logins_refused": 0}


def check_session(user: int) -> int:
    """A page view: is this visitor logged in?"""
    return 200 if r.get(f"session:{user}") else 401


def login(n: int) -> int:
    """A login stores a new session (no TTL: it lasts until logout)."""
    profile = {"user": n, "cart": [], "prefs": "x" * 6000}  # about 6 KB with the saved cart and preferences
    # TODO: what happens to this call when Redis is out of memory?
    r.set(f"session:new:{n}", json.dumps(profile))
    stats["logins_ok"] += 1
    return 200


for i in range(600):
    status = login(i // 2) if i % 2 else check_session(rng.randrange(1000))
    stats["served"] += 1

print("used_memory:", r.info("memory")["used_memory_human"], "of", r.config_get("maxmemory")["maxmemory"], "bytes")
print(json.dumps(stats))
