# expect: pass
# Alternative: lists idle entries with XPENDING (IDLE filter), dead-letters by times_delivered, and claims the rest with XCLAIM.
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


def deliveries(entry_ids: list[str]) -> dict[str, int]:
    """How many times each of these entries has been delivered (from the pending list)."""
    rows = r.xpending_range(STREAM, GROUP, "-", "+", 1000, consumername=ME)
    return {row["message_id"]: row["times_delivered"] for row in rows if row["message_id"] in entry_ids}


def recover() -> None:
    """Take over entries idle for CLAIM_IDLE_MS, whoever holds them."""
    idle = r.xpending_range(STREAM, GROUP, "-", "+", 100, idle=CLAIM_IDLE_MS)
    for row in idle:
        entry_id = row["message_id"]
        claimed = r.xclaim(STREAM, GROUP, ME, CLAIM_IDLE_MS, [entry_id])
        if not claimed:
            continue  # someone else took it, or it was deleted
        _id, fields = claimed[0]
        if row["times_delivered"] + 1 > MAX_DELIVERIES:
            r.xadd(DEAD, {**fields, "original_id": entry_id, "deliveries": row["times_delivered"] + 1})
            r.xack(STREAM, GROUP, entry_id)
        else:
            handle(entry_id, fields)


while True:
    recover()
    new = r.xreadgroup(GROUP, ME, {STREAM: ">"}, count=10)
    for _stream, entries in new:
        for entry_id, fields in entries:
            handle(entry_id, fields)
    if not new and pending_count() == 0:
        break
    time.sleep(0.1)

print(f"{r.get('mailer:sends')} emails sent, {pending_count()} entries still pending")
