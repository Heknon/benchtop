# expect: pass
# valid alternative: redis-py's Lock with the buyer's token (SET NX PX to acquire, token-checked Lua release)
import os
import threading
import time
import uuid

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
HOLD_MS = 5000  # how long a buyer may sit at checkout

# Delete the hold only if it is still ours: the check and the DEL in one atomic step.
RELEASE = r.register_script("""
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
""")


def hold_seat(seat: str, token: str, ttl_ms: int = HOLD_MS) -> bool:
    return r.lock(f"hold:{seat}", timeout=ttl_ms / 1000).acquire(blocking=False, token=token)


def release_seat(seat: str, token: str) -> bool:
    lock = r.lock(f"hold:{seat}")
    lock.local.token = token
    try:
        lock.release()
        return True
    except redis.exceptions.LockError:
        return False


# ---- the traffic (no need to change anything below) ----
def token(buyer: str) -> str:
    return f"{buyer}-{uuid.uuid4().hex[:8]}"


# 1. Ten buyers click on seat A12 at the same moment.
start = threading.Barrier(10, timeout=10)


def buyer(n: int) -> None:
    me = token(f"buyer-{n}")
    start.wait()
    if hold_seat("gig-7:A12", me):
        r.rpush("booked:gig-7:A12", f"buyer-{n}")
        time.sleep(0.2)  # payment
        release_seat("gig-7:A12", me)


threads = [threading.Thread(target=buyer, args=(n,)) for n in range(10)]
for t in threads:
    t.start()
for t in threads:
    t.join()
print("A12 booked by:", r.lrange("booked:gig-7:A12", 0, -1))

# 2. Buyer X holds B7 for 300 ms but takes 600 ms; buyer Y holds B7 in the meantime.
x = token("buyer-x")
hold_seat("gig-7:B7", x, ttl_ms=300)
time.sleep(0.45)
y = token("buyer-y")
print("Y holds B7:", hold_seat("gig-7:B7", y))
time.sleep(0.15)
print("X releases B7 late:", release_seat("gig-7:B7", x))

# 3. Buyer X holds B8 for 400 ms and releases it after 100 ms, but Redis's reply to that
#    release is delayed (the lab holds it back). Buyer Y comes for B8 600 ms in.
x = token("buyer-x")
hold_seat("gig-7:B8", x, ttl_ms=400)
y = token("buyer-y")
late = threading.Thread(target=lambda: (time.sleep(0.6), print("Y holds B8:", hold_seat("gig-7:B8", y))))
late.start()
time.sleep(0.1)
print("X releases B8:", release_seat("gig-7:B8", x))
late.join()

# 4. Buyer Z holds C3 and closes the browser: nobody ever releases it.
hold_seat("gig-7:C3", token("buyer-z"))
print("holds left:", {k: r.get(k) for k in sorted(r.scan_iter("hold:*"))})
