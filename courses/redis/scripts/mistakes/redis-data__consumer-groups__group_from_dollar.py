# expect: fail Every order got its email
# Creates the group at `$`, so it only delivers entries added later and the 200 existing orders are never sent.
import os
import threading

import redis

from mailer import send

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

STREAM, GROUP = "orders", "mailer"

try:
    # Start at "0": the group delivers every entry already in the stream.
    r.xgroup_create(STREAM, GROUP, id="$", mkstream=True)
except redis.ResponseError as e:
    if "BUSYGROUP" not in str(e):  # the group exists already: fine
        raise


def worker(name: str) -> None:
    """Two of these run at once. Together they must send each order's email once."""
    while True:
        # ">" = entries never delivered to anyone in this group; each goes to one consumer.
        reply = r.xreadgroup(GROUP, name, {STREAM: ">"}, count=10, block=500)
        if not reply:
            return
        for _stream, entries in reply:
            for entry_id, fields in entries:
                send(r, fields["order_id"])
                r.xack(STREAM, GROUP, entry_id)  # done: remove it from the pending list


threads = [threading.Thread(target=worker, args=(f"worker-{n}",)) for n in (1, 2)]
for t in threads:
    t.start()
for t in threads:
    t.join()
print(f"sent {r.get('mailer:sends')} emails for {r.scard('mailer:orders')} orders")
