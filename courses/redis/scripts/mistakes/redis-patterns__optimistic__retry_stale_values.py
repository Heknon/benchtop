# expect: fail tickets:u[1-4]
# retries on WatchError but with the balances it read before the first attempt
import json
import os
import threading

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)


def transfer(src: str, dst: str, n: int) -> bool:
    """Move n tickets from src to dst if src has them; False if it doesn't."""
    a, b = f"tickets:{src}", f"tickets:{dst}"
    have, other = int(r.get(a) or 0), int(r.get(b) or 0)  # read once
    if have < n:
        return False
    with r.pipeline() as p:
        while True:
            try:
                p.watch(a, b)
                p.multi()
                p.set(a, have - n)
                p.set(b, other + n)
                p.execute()
                return True
            except redis.WatchError:
                continue


# ---- the traffic (no need to change anything below) ----
applied, refused, failed = 0, 0, []
count = threading.Lock()


def worker(src: str, dst: str, n: int, times: int) -> None:
    global applied, refused
    for _ in range(times):
        try:
            ok = transfer(src, dst, n)
        except Exception as e:
            failed.append(f"{type(e).__name__}: {e}")
            continue
        with count:
            if ok:
                applied += 1
            else:
                refused += 1


jobs = [("u1", "u2", 1, 50)] * 4 + [("u3", "u2", 2, 50)] * 4 + [("u4", "u2", 1, 10)] * 3
threads = [threading.Thread(target=worker, args=job) for job in jobs]
for t in threads:
    t.start()
for t in threads:
    t.join()
for f in failed[:3]:
    print("transfer raised", f)
print({u: r.get(f"tickets:{u}") for u in ("u1", "u2", "u3", "u4")})
print(json.dumps({"applied": applied, "refused": refused, "raised": len(failed)}))
