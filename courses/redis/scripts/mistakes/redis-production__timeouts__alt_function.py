# expect: pass
# valid alternative: the idempotent charge as a Redis function loaded once and called with FCALL
import json
import os

import redis

TIMEOUT = 0.5
r = redis.Redis(host=os.environ["REDIS_HOST"], port=int(os.environ["REDIS_PORT"]), password=os.environ["REDIS_PASSWORD"],
                socket_timeout=TIMEOUT, socket_connect_timeout=TIMEOUT, decode_responses=True)
print(f"socket_timeout={TIMEOUT}")

# Applies a payment once: a repeat of the same id (a retry after a lost reply) changes nothing.
r.function_load("""#!lua name=payments
redis.register_function('apply_payment', function(KEYS, ARGV)
  if redis.call('SET', KEYS[1], '1', 'NX', 'EX', 86400) then
    return redis.call('INCRBY', KEYS[2], ARGV[1])
  end
  return false
end)
""", replace=True)


def charge(payment_id: str, amount: int) -> bool:
    for _ in range(5):
        try:
            r.fcall("apply_payment", 2, f"pay:{payment_id}", "wallet:spent", amount)
            return True  # applied now, or by an earlier attempt whose reply was lost
        except (redis.TimeoutError, redis.ConnectionError) as e:
            print(f"{payment_id}: {type(e).__name__}, trying again (safe: the payment has an id)")
    return False


charged = sum(charge(f"pay-{i}", 10) for i in range(20))
print("wallet:spent =", r.get("wallet:spent"))
print(json.dumps({"charged": charged}))
