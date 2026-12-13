# expect: fail listpack
# shortens the field names but keeps the full user agent in every session
import json
import os
import random

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
rng = random.Random(7)

# The five browsers most of gigtix's visitors use; every session stores one of them in full.
USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148",
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.6478.71 Mobile Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:127.0) Gecko/20100101 Firefox/127.0 (gigtix desktop web, build 2026.11)",
]
SESSIONS = 2000
TTL = 1800


def session(i: int) -> dict:
    return {"user_id": str(1000 + i), "csrf": f"{rng.getrandbits(128):032x}", "cart": "", "created": str(1765500000 + i),
            "ua": USER_AGENTS[i % len(USER_AGENTS)]}


# --- Today's layout (don't change it): one hash per session, the full user agent inside.
p = r.pipeline(transaction=False)
for i in range(SESSIONS):
    p.hset(f"session:{i}", mapping=session(i))
    p.expire(f"session:{i}", TTL)
p.execute()

# --- Measure: ask Redis what a session costs, on a sample of keys.
sample = [f"session:{i}" for i in range(0, SESSIONS, 40)]
p = r.pipeline(transaction=False)
for k in sample:
    p.memory_usage(k)
sizes = p.execute()
per_session = sum(sizes) / len(sizes)
print(f"session:0 is encoded as {r.object('encoding', 'session:0')}, {sizes[0]} bytes")

# --- A cheaper layout: the user agent goes into a lookup shared by every session, and the
# session keeps a short id. Every value is now under hash-max-listpack-value (64 bytes),
# so the hash stays a compact listpack.
rng = random.Random(7)  # the same sessions again
p = r.pipeline(transaction=False)
for n, ua in enumerate(USER_AGENTS):
    p.hset("ua", n, ua)
for i in range(SESSIONS):
    s = session(i)
    s = {"u": s["user_id"], "csrf": s["csrf"], "c": s["cart"], "t": s["created"], "a": s["ua"]}
    p.hset(f"v2:session:{i}", mapping=s)
    p.expire(f"v2:session:{i}", TTL)
p.execute()

p = r.pipeline(transaction=False)
for k in sample:
    p.memory_usage("v2:" + k)
new_sizes = p.execute()
new_per_session = sum(new_sizes) / len(new_sizes)
print(f"v2:session:0 is encoded as {r.object('encoding', 'v2:session:0')}, {new_sizes[0]} bytes")

print(json.dumps({
    "bytes_per_session": round(per_session),
    "mb_per_million": round(per_session * 1_000_000 / 1e6),
    "new_bytes_per_session": round(new_per_session),
}))
