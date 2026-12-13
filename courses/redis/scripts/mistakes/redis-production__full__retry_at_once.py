# expect: fail matches the writes Redis refused
# retries a refused write straight away, up to five times
import json
import os
import random

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
rng = random.Random(7)
stats = {"served": 0, "logins_ok": 0, "logins_refused": 0}


def check_session(user: int) -> int:
    """A page view: is this visitor logged in? Reads keep working when memory is full."""
    return 200 if r.get(f"session:{user}") else 401


def login(n: int) -> int:
    """A login stores a new session (no TTL: it lasts until logout)."""
    profile = {"user": n, "cart": [], "prefs": "x" * 6000}  # about 6 KB with the saved cart and preferences
    try:
        for attempt in range(5):
            try:
                r.set(f"session:new:{n}", json.dumps(profile))
                break
            except redis.exceptions.OutOfMemoryError:
                if attempt == 4:
                    raise
    except redis.exceptions.OutOfMemoryError:
        # Redis refused the write: memory is full and nothing may be evicted. The command did
        # not run, so there is nothing to undo. Tell this visitor to try again; keep serving.
        stats["logins_refused"] += 1
        return 503
    stats["logins_ok"] += 1
    return 200


for i in range(600):
    status = login(i // 2) if i % 2 else check_session(rng.randrange(1000))
    stats["served"] += 1

print("used_memory:", r.info("memory")["used_memory_human"], "of", r.config_get("maxmemory")["maxmemory"], "bytes")
print(json.dumps(stats))
