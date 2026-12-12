# expect: pass
# valid alternative: the sliding window as one Lua script that records only allowed requests
import json
import os
import time
import uuid

import redis

LIMIT = 10      # requests
WINDOW_S = 2    # per 2 seconds, per user
# A request handler gives up on Redis after 0.5 s, like a web worker with a deadline.
r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True, socket_timeout=0.5)

SLIDE = r.register_script("""
local now = tonumber(ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, now - tonumber(ARGV[2]) / 1000)
local count = redis.call('ZCARD', KEYS[1]) + 1
if count <= tonumber(ARGV[4]) then
  redis.call('ZADD', KEYS[1], now, ARGV[1] .. '-' .. ARGV[3])  -- only allowed requests count
end
redis.call('PEXPIRE', KEYS[1], ARGV[2])
return count
""")


def allow(user: str) -> bool:
    """True if this request is within the user's limit."""
    key = f"rl:{user}"
    now = time.time()
    # One transaction: drop requests older than the window, record this one, count, and
    # (re)set the TTL. Redis runs all four or none, whatever happens to this process after.
    count = SLIDE(keys=[key], args=[now, WINDOW_S * 1000, uuid.uuid4().hex, LIMIT])
    return count <= LIMIT


# ---- the traffic (no need to change anything below) ----
# 1. u1 sends 10 requests. Redis's reply to the very first command is delayed 1.5 s (the
#    lab holds it); the handler times out and that request dies halfway.
died = 0
for _ in range(10):
    try:
        allow("u1")
    except (redis.TimeoutError, redis.ConnectionError):
        died += 1
time.sleep(WINDOW_S + 0.3)  # a full window later, u1 comes back for 5 more
u1_after = sum(allow("u1") for _ in range(5))

# 2. u2 sends one request just after a window boundary, then 10 just before the next
#    boundary and 10 just after it.
time.sleep(WINDOW_S - time.time() % WINDOW_S + 0.05)  # boundaries at multiples of WINDOW_S
allowed_at = []
if allow("u2"):
    allowed_at.append(time.time())
time.sleep(WINDOW_S - time.time() % WINDOW_S - 0.25)
for burst in range(2):
    for _ in range(10):
        if allow("u2"):
            allowed_at.append(time.time())
    if burst == 0:
        time.sleep(WINDOW_S - time.time() % WINDOW_S + 0.1)
most = max(sum(1 for t in allowed_at if s <= t < s + WINDOW_S) for s in allowed_at) if allowed_at else 0

print(f"u1: {died} request(s) died, {u1_after}/5 allowed a window later; u2: {len(allowed_at)}/21 allowed, at most {most} in {WINDOW_S} s")
print(json.dumps({"u1_died": died, "u1_after_window": u1_after, "u2_allowed": len(allowed_at), "u2_most_in_window": most}))
