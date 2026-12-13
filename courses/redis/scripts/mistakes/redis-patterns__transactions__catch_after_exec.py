# expect: fail stock:gig-7
# keeps the transaction and catches the error EXEC returns, but the commands that worked stay applied
import json
import os

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)


def checkout(order: dict) -> bool:
    # TODO: the transaction runs all four commands, and if one fails the others stay applied.
    # Make sure a bad order changes nothing, and is reported as not accepted.
    p = r.pipeline(transaction=True)
    p.decrby("stock:gig-7", order["qty"])
    p.incrby("sold:gig-7", order["qty"])
    p.incrby("revenue:gig-7", order["cents"])
    p.rpush("orders:gig-7", order["id"])
    try:
        p.execute()
    except redis.ResponseError as e:
        print(f"{order['id']}: transaction failed: {e}")
        return False
    return True


# ---- the traffic (no need to change anything below) ----
ORDERS = [
    {"id": "o1", "qty": 2, "cents": 9800},
    {"id": "o2", "qty": 1, "cents": 4900},
    {"id": "o3", "qty": 4, "cents": 19600},
    {"id": "o4", "qty": 3, "cents": 14700},
    {"id": "o5", "qty": -2, "cents": -9800},     # a refund sent to the wrong endpoint
    {"id": "o6", "qty": 2, "cents": 9800},
    {"id": "o7", "qty": 1, "cents": 4900},
    {"id": "o8", "qty": 1, "cents": "4900.0"},   # a price that went through a float
    {"id": "o9", "qty": 5, "cents": 24500},
    {"id": "o10", "qty": 2, "cents": 9800},
]
accepted = 0
for order in ORDERS:
    try:
        accepted += checkout(order)
    except redis.ResponseError as e:
        print(f"{order['id']}: failed: {e}")
print({k: r.get(k) for k in ("stock:gig-7", "sold:gig-7", "revenue:gig-7")})
print(json.dumps({"accepted": accepted, "rejected": len(ORDERS) - accepted}))
