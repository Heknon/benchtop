# expect: pass
# valid alternative: WATCH the seat record, compare the fence in Python, write in MULTI/EXEC
import json
import os
import threading
import time
import uuid

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# The booking store refuses a write carrying an older fencing token than one it has seen.
BOOK = r.register_script("""
local seen = tonumber(redis.call('HGET', KEYS[1], 'fence') or '0')
if tonumber(ARGV[3]) < seen then
  return 0
end
redis.call('HSET', KEYS[1], 'buyer', ARGV[1], 'status', ARGV[2], 'fence', ARGV[3])
return 1
""")


def book(seat: str, buyer: str, status: str, fence: int) -> bool:
    """Write the seat's booking record; False if the store refused it."""
    key = f"seat:{seat}"
    with r.pipeline() as p:
        while True:
            try:
                p.watch(key)
                seen = int(p.hget(key, "fence") or 0)
                if fence < seen:
                    p.unwatch()
                    return False
                p.multi()
                p.hset(key, mapping={"buyer": buyer, "status": status, "fence": fence})
                p.execute()
                return True
            except redis.WatchError:
                continue


# ---- the seat holds (from the previous lesson; leave them as they are) ----
LOCK_TTL_MS = 500
RELEASE = r.register_script("if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end return 0")


def acquire(seat: str, buyer: str):
    """Hold the seat; returns (owner token, fencing token), or None if someone holds it."""
    token = f"{buyer}-{uuid.uuid4().hex[:8]}"
    if not r.execute_command("SET", f"hold:{seat}", token, "PX", LOCK_TTL_MS, "NX"):
        return None
    return token, r.incr(f"fence:{seat}")  # a number that grows with every hold of this seat


def release(seat: str, token: str) -> None:
    RELEASE(keys=[f"hold:{seat}"], args=[token])


# ---- the traffic (no need to change anything below) ----
stale_refused, problems = 0, []


def checkout(seat: str, buyer: str, start_after: float, payment_s: float) -> None:
    global stale_refused
    time.sleep(start_after)
    held = acquire(seat, buyer)
    if held is None:
        problems.append(f"{buyer} could not hold {seat}")
        return
    token, fence = held
    book(seat, buyer, "pending", fence)
    time.sleep(payment_s)  # the payment provider
    if book(seat, buyer, "paid", fence):
        r.xadd("orders", {"seat": seat, "buyer": buyer, "fence": fence})
    else:
        stale_refused += 1
    release(seat, token)


threads = []
for seat in [f"gig-7:A{i}" for i in range(1, 6)]:
    # A's payment stalls for 1.5 s, three times the hold's TTL. B arrives 0.8 s in and pays fast.
    threads.append(threading.Thread(target=checkout, args=(seat, "buyer-a", 0, 1.5)))
    threads.append(threading.Thread(target=checkout, args=(seat, "buyer-b", 0.8, 0.1)))
for t in threads:
    t.start()
for t in threads:
    t.join()

orders = r.xrange("orders")
sold = {}
for _, o in orders:
    sold.setdefault(o["seat"], []).append(o["buyer"])
for p in problems:
    print(p)
for seat, buyers in sorted(sold.items()):
    print(seat, "sold to", ", ".join(buyers))
print(json.dumps({"orders": len(orders), "double_booked": sum(len(b) > 1 for b in sold.values()), "stale_refused": stale_refused}))
