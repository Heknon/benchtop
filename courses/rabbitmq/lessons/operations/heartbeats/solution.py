import functools
import json
import os
import threading
import time
import urllib.request

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])
params.heartbeat = 3  # keep this: dead peers must be noticed within seconds
LEDGER = os.environ["LEDGER_URL"]
JOBS = 5


def render(job: dict) -> None:
    """The slow part: 8 seconds of CPU or I/O per job. Don't change it."""
    time.sleep(8)
    body = json.dumps({"id": job["id"]}).encode()
    req = urllib.request.Request(f"{LEDGER}/apply", data=body, headers={"content-type": "application/json"}, method="POST")
    urllib.request.urlopen(req, timeout=10).read()


connection = pika.BlockingConnection(params)
channel = connection.channel()
channel.basic_qos(prefetch_count=1)
done = 0


def ack(delivery_tag: int) -> None:
    """Runs on the connection's thread, which owns the channel."""
    global done
    channel.basic_ack(delivery_tag=delivery_tag)
    done += 1
    print(f"rendered {done}/{JOBS}", flush=True)


def work(delivery_tag: int, body: bytes) -> None:
    render(json.loads(body))
    connection.add_callback_threadsafe(functools.partial(ack, delivery_tag))


def on_message(ch, method, properties, body):
    threading.Thread(target=work, args=(method.delivery_tag, body), daemon=True).start()


channel.basic_consume("renders", on_message)
while done < JOBS:
    # Keeps the socket serviced: heartbeats go out while the worker renders.
    connection.process_data_events(time_limit=1)
connection.close()
