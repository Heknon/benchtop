import os
import threading

import redis

from mailer import send

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

STREAM, GROUP = "orders", "mailer"

# TODO: create the consumer group (it may exist already)


def worker(name: str) -> None:
    """Two of these run at once. Together they must send each order's email once."""
    last_id = "0"
    while True:
        # TODO: read as consumer `name` of the group, and acknowledge what you processed
        reply = r.xread({STREAM: last_id}, count=10, block=500)
        if not reply:
            return
        for _stream, entries in reply:
            for entry_id, fields in entries:
                send(r, fields["order_id"])
                last_id = entry_id


threads = [threading.Thread(target=worker, args=(f"worker-{n}",)) for n in (1, 2)]
for t in threads:
    t.start()
for t in threads:
    t.join()
print(f"sent {r.get('mailer:sends')} emails for {r.scard('mailer:orders')} orders")
