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

# --- Measure. TODO: this counts the characters the program sent, not what Redis stores.
s = r.hgetall("session:0")
per_session = sum(len(k) + len(v) for k, v in s.items())

# --- A cheaper layout. TODO: write the same 2,000 sessions as v2:session:<i> in a layout
# that costs less, and measure it the same way.
rng = random.Random(7)  # the same sessions again
p = r.pipeline(transaction=False)
for i in range(SESSIONS):
    p.hset(f"v2:session:{i}", mapping=session(i))
    p.expire(f"v2:session:{i}", TTL)
p.execute()
new_per_session = per_session

print(json.dumps({
    "bytes_per_session": round(per_session),
    "mb_per_million": round(per_session * 1_000_000 / 1e6),
    "new_bytes_per_session": round(new_per_session),
}))
