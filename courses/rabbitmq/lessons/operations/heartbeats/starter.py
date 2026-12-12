import json
import os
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


def on_message(ch, method, properties, body):
    global done
    # TODO: while render() runs, this thread can't answer heartbeats, and the
    # broker drops the connection. Do the work on another thread, and ack
    # from the connection's thread with connection.add_callback_threadsafe.
    render(json.loads(body))
    ch.basic_ack(delivery_tag=method.delivery_tag)
    done += 1
    print(f"rendered {done}/{JOBS}", flush=True)
    if done == JOBS:
        ch.stop_consuming()


channel.basic_consume("renders", on_message)
channel.start_consuming()
connection.close()
