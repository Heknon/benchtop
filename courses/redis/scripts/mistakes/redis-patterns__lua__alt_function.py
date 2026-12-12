# expect: pass
# valid alternative: a Redis function loaded once at startup and called with FCALL; functions survive SCRIPT FLUSH
import json
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# register_script runs the script by its SHA and, if Redis answers NOSCRIPT, loads it again.
r.function_load("""#!lua name=seats
redis.register_function('take_seats', function(KEYS, ARGV)
local left = tonumber(redis.call('GET', KEYS[1]) or '0')
local n = tonumber(ARGV[2])
if left < n then
  return -1
end
redis.call('HSET', KEYS[2], ARGV[1], n)
return redis.call('DECRBY', KEYS[1], n)
end)
""", replace=True)


def take_seats(buyer: str, n: int) -> int:
    """Seats left after taking n for buyer, or -1 if there aren't enough."""
    return int(r.fcall("take_seats", 2, "seats:gig-7", "buyers:gig-7", buyer, n))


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
