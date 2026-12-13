# expect: fail claimed idle entries
# Re-reads its own pending entries with XREADGROUP id 0 instead of claiming, so worker-1's 20 entries are never taken over.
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
    """Retry what is still pending: re-read this consumer's own pending entries (id 0)."""
    reply = r.xreadgroup(GROUP, ME, {STREAM: "0"}, count=50)
    claimed = reply[0][1] if reply else []
    if True:
        counts = deliveries([entry_id for entry_id, _ in claimed])
        for entry_id, fields in claimed:
            if counts.get(entry_id, 0) >= MAX_DELIVERIES:
                # A poison entry: park it where a person can look at it, and stop retrying.
                r.xadd(DEAD, {**fields, "original_id": entry_id, "deliveries": counts[entry_id]})
                r.xack(STREAM, GROUP, entry_id)
            else:
                handle(entry_id, fields)
        return


deadline = time.monotonic() + 5
while time.monotonic() < deadline:
    recover()
    new = r.xreadgroup(GROUP, ME, {STREAM: ">"}, count=10)
    for _stream, entries in new:
        for entry_id, fields in entries:
            handle(entry_id, fields)
    if not new and pending_count() == 0:
        break
    time.sleep(0.1)

print(f"{r.get('mailer:sends')} emails sent, {pending_count()} entries still pending")
