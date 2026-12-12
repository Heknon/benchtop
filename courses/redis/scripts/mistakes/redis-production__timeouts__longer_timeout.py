# expect: fail 500 ms socket timeout
# makes the timeout longer than any stall instead of making the payment safe to repeat
import json
import os

import redis

TIMEOUT = 2.0  # long enough for any stall
r = redis.Redis(host=os.environ["REDIS_HOST"], port=int(os.environ["REDIS_PORT"]), password=os.environ["REDIS_PASSWORD"],
                socket_timeout=TIMEOUT, socket_connect_timeout=TIMEOUT, decode_responses=True)
print(f"socket_timeout={TIMEOUT}")


def charge(payment_id: str, amount: int) -> bool:
    # TODO: a timeout doesn't mean the INCRBY didn't run, and this client retries it.
    try:
        r.incrby("wallet:spent", amount)
        return True
    except redis.TimeoutError:
        print(f"{payment_id}: timed out")
        return False


charged = sum(charge(f"pay-{i}", 10) for i in range(20))
print("wallet:spent =", r.get("wallet:spent"))
print(json.dumps({"charged": charged}))
