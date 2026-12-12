# expect: fail appended with a cap
# Appends without a cap and runs XTRIM every 100 orders, so the stream overshoots in between.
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
        # XADD orders MAXLEN ~ 1000 * ...: trim in whole blocks, cheaply.
        r.xadd("orders", order)
        if n % 100 == 99:
            r.xtrim("orders", maxlen=1000, approximate=True)
    done.set()


def follow() -> None:
    """Print each new order as it arrives (a dashboard, an email sender...)."""
    # Start after the newest entry that exists now ("0-0" if there is none yet), then
    # always continue after the last entry received. "$" would mean "after whatever is
    # newest at the moment of each call", and a call that times out would lose its place.
    newest = r.xrevrange("orders", count=1)
    last_id = newest[0][0] if newest else "0-0"
    while True:
        reply = r.xread({"orders": last_id}, block=200, count=500)
        for _stream, entries in reply:
            for entry_id, fields in entries:
                received.append(fields["order_id"])
                last_id = entry_id
        if not reply and done.is_set():
            return


reader = threading.Thread(target=follow)
reader.start()
time.sleep(0.5)  # the reader is up and waiting before the first order arrives
produce()
reader.join()
print(json.dumps({"received": len(received), "last_order": received[-1] if received else None}))
