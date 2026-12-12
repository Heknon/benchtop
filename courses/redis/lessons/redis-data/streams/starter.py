import json
import os
import threading
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

ORDERS = 1500
done = threading.Event()
received = []


def produce() -> None:
    for n in range(ORDERS):
        order = {"order_id": f"order-{n}", "seat": f"A{n % 120}", "amount": "35"}
        # TODO: the stream must not grow for ever: keep about the last 1000 orders
        r.xadd("orders", order)
    done.set()


def follow() -> None:
    """Print each new order as it arrives (a dashboard, an email sender...)."""
    while True:
        # TODO: this asks only for entries added after *this* call, every time
        reply = r.xread({"orders": "$"}, block=200)
        for _stream, entries in reply:
            for entry_id, fields in entries:
                received.append(fields["order_id"])
        if not reply and done.is_set():
            return


reader = threading.Thread(target=follow)
reader.start()
time.sleep(0.5)  # the reader is up and waiting before the first order arrives
produce()
reader.join()
print(json.dumps({"received": len(received), "last_order": received[-1] if received else None}))
