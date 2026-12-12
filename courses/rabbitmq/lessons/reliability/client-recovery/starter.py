import json
import os
import urllib.request

import pika

LEDGER = os.environ["LEDGER_URL"] + "/apply"


def process(task: dict) -> None:
    req = urllib.request.Request(LEDGER, data=json.dumps({"id": task["id"]}).encode(),
                                 headers={"content-type": "application/json"}, method="POST")
    urllib.request.urlopen(req).read()


# TODO: survive the connection being closed: reconnect (to any node in
#       AMQP_NODES), redeclare, and continue. Stop after 6 s with nothing to do.
conn = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
ch = conn.channel()
ch.queue_declare("tasks", durable=True)
ch.basic_qos(prefetch_count=10)
for method, props, body in ch.consume("tasks", inactivity_timeout=6):
    if method is None:
        break
    task = json.loads(body)
    process(task)
    ch.basic_ack(method.delivery_tag)
    print("done", task["id"])
conn.close()
