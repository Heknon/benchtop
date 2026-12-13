import json
import os
import threading

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)


def transfer(src: str, dst: str, n: int) -> bool:
    """Move n tickets from src to dst if src has them; False if it doesn't."""
    a, b = f"tickets:{src}", f"tickets:{dst}"
    with r.pipeline() as p:
        while True:
            try:
                p.watch(a, b)                  # EXEC fails if either changes from here on
                have = int(p.get(a) or 0)
                if have < n:
                    p.unwatch()
                    return False
                other = int(p.get(b) or 0)
                p.multi()
                p.set(a, have - n)
                p.set(b, other + n)
                p.execute()
                return True
            except redis.WatchError:
                # TODO: another transfer changed one of the balances first, so EXEC did
                # nothing. This transfer is lost.
                print(f"{src}->{dst}: WatchError, giving up")
                return False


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
