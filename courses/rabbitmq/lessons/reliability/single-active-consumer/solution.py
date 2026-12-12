import json
import os
import threading
import time
import urllib.request

import pika

URL = os.environ["AMQP_URL"]
LEDGER = os.environ["LEDGER_URL"] + "/apply"
ACCOUNTS = ["acct-a", "acct-b", "acct-c"]
TOTAL = 60
applied = 0
lock = threading.Lock()

setup = pika.BlockingConnection(pika.URLParameters(URL))
ch = setup.channel()
# One consumer receives at a time; the other waits as a standby.
ch.queue_declare("updates", durable=True, arguments={"x-single-active-consumer": True})
for i in range(TOTAL):
    update = {"id": f"upd-{i + 1}", "account": ACCOUNTS[i % len(ACCOUNTS)], "seq": i}
    ch.basic_publish("", "updates", json.dumps(update).encode(), pika.BasicProperties(delivery_mode=2))
setup.close()
print(f"published {TOTAL} updates")


def apply(update: dict) -> None:
    body = {"id": update["id"], "key": update["account"], "seq": update["seq"]}
    req = urllib.request.Request(LEDGER, data=json.dumps(body).encode(), headers={"content-type": "application/json"}, method="POST")
    urllib.request.urlopen(req).read()


def consumer(name: str) -> None:
    global applied
    conn = pika.BlockingConnection(pika.URLParameters(URL))
    ch = conn.channel()
    ch.basic_qos(prefetch_count=5)
    idle_since = time.monotonic()
    for method, props, body in ch.consume("updates", inactivity_timeout=0.5):
        with lock:
            done = applied >= TOTAL
        if done or time.monotonic() - idle_since > 8:
            break
        if method is None:
            continue
        update = json.loads(body)
        apply(update)
        ch.basic_ack(method.delivery_tag)
        idle_since = time.monotonic()
        with lock:
            applied += 1
        print(name, "applied", update["account"], update["seq"])
    conn.close()


threads = [threading.Thread(target=consumer, args=(n,)) for n in ("A", "B")]
for t in threads:
    t.start()
for t in threads:
    t.join()
