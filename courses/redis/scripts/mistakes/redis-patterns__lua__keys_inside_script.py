# expect: fail declared 0 keys
# uses register_script (survives the flush) but names the keys inside the script and passes none
import json
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# register_script runs the script by its SHA and, if Redis answers NOSCRIPT, loads it again.
TAKE = r.register_script("""
local left = tonumber(redis.call('GET', 'seats:gig-7') or '0')
local n = tonumber(ARGV[2])
if left < n then
  return -1
end
redis.call('HSET', 'buyers:gig-7', ARGV[1], n)
return redis.call('DECRBY', 'seats:gig-7', n)
""")


def take_seats(buyer: str, n: int) -> int:
    """Seats left after taking n for buyer, or -1 if there aren't enough."""
    return TAKE(args=[buyer, n])


# ---- the traffic (no need to change anything below) ----
ops = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True, client_name="ops")
took, sold_out, errors = 0, 0, []
for i in range(60):
    if i == 30:
        # Halfway through, the script cache is emptied, as by a restart, a failover to a
        # replica, or an operator running SCRIPT FLUSH. The data stays.
        ops.script_flush()
    try:
        if take_seats(f"fan{i}", 2) >= 0:
            took += 1
        else:
            sold_out += 1
    except redis.RedisError as e:
        errors.append(f"fan{i}: {type(e).__name__}: {e}")
for e in errors[:3]:
    print(e)
print("seats left:", r.get("seats:gig-7"))
print(json.dumps({"took": took, "sold_out": sold_out, "errors": len(errors)}))
