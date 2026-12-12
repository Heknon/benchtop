import os
import time

import redis

from mailer import BadAddress, send

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

STREAM, GROUP, ME = "orders", "mailer", "worker-2"
CLAIM_IDLE_MS = 500   # an entry pending this long belongs to a consumer that is stuck or dead
MAX_DELIVERIES = 3    # after this many attempts, stop retrying and set the entry aside
DEAD = "orders:dead"


def handle(entry_id: str, fields: dict) -> None:
    try:
        send(r, fields["order_id"])
    except BadAddress as e:
        print(f"failed: {e}")
        return  # not acknowledged: it stays pending
    r.xack(STREAM, GROUP, entry_id)


def pending_count() -> int:
    return r.xpending(STREAM, GROUP)["pending"]


while True:
    # TODO: claim entries that have been pending longer than CLAIM_IDLE_MS (from any
    #       consumer) and handle them; move entries delivered MAX_DELIVERIES times to DEAD
    new = r.xreadgroup(GROUP, ME, {STREAM: ">"}, count=10)
    for _stream, entries in new:
        for entry_id, fields in entries:
            handle(entry_id, fields)
    if not new:
        break  # TODO: keep going while anything is still pending
    time.sleep(0.1)

print(f"{r.get('mailer:sends')} emails sent, {pending_count()} entries still pending")
