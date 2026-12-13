# expect: fail charged once
# records the payment id with SET NX, then INCRBY in a second round trip
import json
import os

import redis

TIMEOUT = 0.5
r = redis.Redis(host=os.environ["REDIS_HOST"], port=int(os.environ["REDIS_PORT"]), password=os.environ["REDIS_PASSWORD"],
                socket_timeout=TIMEOUT, socket_connect_timeout=TIMEOUT, decode_responses=True)
print(f"socket_timeout={TIMEOUT}")

# Applies a payment once: a repeat of the same id (a retry after a lost reply) changes nothing.
APPLY = r.register_script("""
if redis.call('SET', KEYS[1], '1', 'NX', 'EX', 86400) then
  return redis.call('INCRBY', KEYS[2], ARGV[1])
end
return false
""")


def charge(payment_id: str, amount: int) -> bool:
    for _ in range(5):
        try:
            if r.set(f"pay:{payment_id}", "1", nx=True, ex=86400):
                r.incrby("wallet:spent", amount)
            return True
        except (redis.TimeoutError, redis.ConnectionError) as e:
            print(f"{payment_id}: {type(e).__name__}, trying again")
    return False


charged = sum(charge(f"pay-{i}", 10) for i in range(20))
print("wallet:spent =", r.get("wallet:spent"))
print(json.dumps({"charged": charged}))
