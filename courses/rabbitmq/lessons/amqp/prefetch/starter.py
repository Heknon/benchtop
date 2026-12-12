import json
import os
import threading
import time
import urllib.request

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])
LEDGER = os.environ["LEDGER_URL"]


def do_job(job: dict, worker: str) -> None:
    body = json.dumps({"id": job["id"], "seq": job["seq"], "key": worker}).encode()
    req = urllib.request.Request(f"{LEDGER}/apply", data=body, headers={"content-type": "application/json"}, method="POST")
    urllib.request.urlopen(req, timeout=10).read()


def worker(name: str, seconds_per_job: float, counts: dict) -> None:
    connection = pika.BlockingConnection(params)  # one connection per thread
    channel = connection.channel()
    # TODO: limit how many unacked messages this consumer may hold.
    for method, properties, body in channel.consume("jobs", inactivity_timeout=1.5):
        if method is None:
            break
        time.sleep(seconds_per_job)
        do_job(json.loads(body), name)
        channel.basic_ack(method.delivery_tag)
        counts[name] = counts.get(name, 0) + 1
    connection.close()


counts: dict = {}
threads = [
    threading.Thread(target=worker, args=("fast", 0.005, counts)),
    threading.Thread(target=worker, args=("slow", 0.050, counts)),
]
started = time.time()
for t in threads:
    t.start()
for t in threads:
    t.join()
print(f"fast did {counts.get('fast', 0)}, slow did {counts.get('slow', 0)} in {time.time() - started:.1f} s")
