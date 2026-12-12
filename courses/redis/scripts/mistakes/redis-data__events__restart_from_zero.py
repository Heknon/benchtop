# expect: fail notified twice
# Moves the events to a stream but keeps its position only in Python, so the new session starts again from 0 and re-notifies everyone.
import json
import multiprocessing as mp
import os
import threading
import time

import redis

from notifier import notify

URL = os.environ["REDIS_URL"]
EVENTS = 100


# --- checkout: announces each paid order
def publish(r, order_id: str) -> None:
    # A stream keeps the event whether or not anyone is reading right now.
    r.xadd("orders:paid", {"order_id": order_id}, maxlen=10000, approximate=True)


# --- the notifier: each session() runs in a process of its own, so nothing in
#     Python memory survives from one session to the next.
def session(ready, limit: int, publisher_done) -> int:
    r = redis.Redis.from_url(URL, decode_responses=True)
    # Where the last session stopped lives in Redis, not in this process.
    last_id = "0"  # from the beginning of the stream
    ready.set()
    handled = 0
    while handled < limit:
        reply = r.xread({"orders:paid": last_id}, count=min(10, limit - handled), block=500)
        if not reply:
            if publisher_done.is_set():
                break
            continue
        for _stream, entries in reply:
            for entry_id, fields in entries:
                notify(r, fields["order_id"])
                last_id = entry_id
                handled += 1
    r.close()
    return handled


# --- the run (leave this part as it is): the notifier restarts after 30 events
def publisher(ready, done) -> None:
    ready.wait()
    r = redis.Redis.from_url(URL, decode_responses=True)
    for n in range(EVENTS):
        publish(r, f"order-{n}")
        time.sleep(0.01)
    done.set()


def run_notifier(ready, limit: int, done) -> None:
    p = mp.get_context("spawn").Process(target=session, args=(ready, limit, done))
    p.start()
    p.join()


if __name__ == "__main__":
    ctx = mp.get_context("spawn")
    ready, done = ctx.Event(), ctx.Event()
    pub = threading.Thread(target=publisher, args=(ready, done))
    pub.start()
    run_notifier(ready, 30, done)    # the first run handles 30 events, then is redeployed
    time.sleep(0.4)                  # the deploy: down for 0.4 s, plus the new process's start
    run_notifier(ctx.Event(), EVENTS, done)
    pub.join()
    r = redis.Redis.from_url(URL, decode_responses=True)
    print(json.dumps({"published": EVENTS, "notified": r.scard("notified")}))
