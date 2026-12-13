# expect: fail each was sent once
# Gives each worker its own group, so both groups deliver every order and each email goes out twice.
import os
import threading

import redis

from mailer import send

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

STREAM, GROUP = "orders", "mailer"

for g in ("mailer-worker-1", "mailer-worker-2"):
    try:
        r.xgroup_create(STREAM, g, id="0", mkstream=True)
    except redis.ResponseError as e:
        if "BUSYGROUP" not in str(e):
            raise


def worker(name: str) -> None:
    """Two of these run at once. Together they must send each order's email once."""
    while True:
        # ">" = entries never delivered to anyone in this group; each goes to one consumer.
        reply = r.xreadgroup(f"{GROUP}-{name}", name, {STREAM: ">"}, count=10, block=500)
        if not reply:
            return
        for _stream, entries in reply:
            for entry_id, fields in entries:
                send(r, fields["order_id"])
                r.xack(STREAM, f"{GROUP}-{name}", entry_id)


threads = [threading.Thread(target=worker, args=(f"worker-{n}",)) for n in (1, 2)]
for t in threads:
    t.start()
for t in threads:
    t.join()
print(f"sent {r.get('mailer:sends')} emails for {r.scard('mailer:orders')} orders")
