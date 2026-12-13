import json
import multiprocessing as mp
import os
import threading
import time

import redis

from notifier import notify

URL = os.environ["REDIS_URL"]
EVENTS = 100
unheard = 0  # events nobody was listening for


# --- checkout: announces each paid order
def publish(r, order_id: str) -> None:
    global unheard
    # TODO: an event published while the notifier is restarting is lost
    receivers = r.publish("orders:paid", order_id)
    unheard += receivers == 0


# --- the notifier: each session() runs in a process of its own, so nothing in
#     Python memory survives from one session to the next.
def session(ready, limit: int, publisher_done) -> int:
    r = redis.Redis.from_url(URL, decode_responses=True)
    # TODO: read the events from somewhere that keeps them, and resume where the last
    #       session stopped
    p = r.pubsub(ignore_subscribe_messages=True)
    p.subscribe("orders:paid")
    ready.set()
    handled = 0
    while handled < limit:
        msg = p.get_message(timeout=0.5)
        if msg is None:
            if publisher_done.is_set():
                break
            continue
        notify(r, msg["data"])
        handled += 1
    p.close()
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
    print(f"{unheard} events were published while nobody listened")
    print(json.dumps({"published": EVENTS, "notified": r.scard("notified")}))
