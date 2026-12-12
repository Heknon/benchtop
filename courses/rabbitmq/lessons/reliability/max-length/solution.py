import json
import os
import threading
import time
import urllib.request

import pika

URL = os.environ["AMQP_URL"]
LEDGER = os.environ["LEDGER_URL"] + "/apply"
TOTAL = 200


def apply(order: dict) -> None:
    req = urllib.request.Request(LEDGER, data=json.dumps({"id": order["id"], "seq": order["seq"]}).encode(),
                                 headers={"content-type": "application/json"}, method="POST")
    urllib.request.urlopen(req).read()


def consume() -> None:
    """Apply each order to the ledger; stop after 5 s with nothing to do."""
    conn = pika.BlockingConnection(pika.URLParameters(URL))
    ch = conn.channel()
    ch.basic_qos(prefetch_count=5)
    for method, props, body in ch.consume("orders", inactivity_timeout=5):
        if method is None:
            break
        apply(json.loads(body))
        ch.basic_ack(method.delivery_tag)
    conn.close()


consumer = threading.Thread(target=consume)
consumer.start()

conn = pika.BlockingConnection(pika.URLParameters(URL))
ch = conn.channel()
ch.confirm_delivery()
retries = 0
for seq in range(TOTAL):
    body = json.dumps({"id": f"ord-{seq}", "seq": seq}).encode()
    while True:
        try:
            ch.basic_publish("", "orders", body, pika.BasicProperties(delivery_mode=2))
            break
        except pika.exceptions.NackError:
            retries += 1  # full: give the consumer a moment, then send the same order again
            time.sleep(0.05)
print(f"published {TOTAL}, {retries} retries after a nack")
conn.close()
consumer.join()
