# expect: fail charged once
# catches the timeout and sends the plain INCRBY again: not idempotent
import json
import os

import redis

TIMEOUT = 0.5
r = redis.Redis(host=os.environ["REDIS_HOST"], port=int(os.environ["REDIS_PORT"]), password=os.environ["REDIS_PASSWORD"],
                socket_timeout=TIMEOUT, socket_connect_timeout=TIMEOUT, decode_responses=True)
print(f"socket_timeout={TIMEOUT}")


def charge(payment_id: str, amount: int) -> bool:
    # TODO: a timeout doesn't mean the INCRBY didn't run, and this client retries it.
    for _ in range(3):
        try:
            r.incrby("wallet:spent", amount)
            return True
        except redis.TimeoutError:
            print(f"{payment_id}: timed out, trying again")
    return False


charged = sum(charge(f"pay-{i}", 10) for i in range(20))
print("wallet:spent =", r.get("wallet:spent"))
print(json.dumps({"charged": charged}))
