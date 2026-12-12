import json
import os
import urllib.error
import urllib.request

import pika

LEDGER = os.environ["LEDGER_URL"] + "/apply"
conn = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
ch = conn.channel()
ch.basic_qos(prefetch_count=10)


def apply(payment: dict) -> None:
    """Charge the card. Raises urllib.error.HTTPError if the downstream refuses."""
    req = urllib.request.Request(LEDGER, data=json.dumps({"id": payment["id"]}).encode(),
                                 headers={"content-type": "application/json"}, method="POST")
    urllib.request.urlopen(req).read()


print("waiting for payments ...")
for method, props, body in ch.consume("payments", inactivity_timeout=4):
    if method is None:
        break  # quiet for 4 s: done
    payment = json.loads(body)
    try:
        apply(payment)
        ch.basic_ack(method.delivery_tag)
        print("applied", payment["id"])
    except urllib.error.HTTPError as e:
        print("failed", payment["id"], e.code)
        # TODO: this puts it straight back at the head of the queue, forever.
        #       Count attempts and park it in `payments.parking` after the third.
        ch.basic_nack(method.delivery_tag, requeue=True)

ch.cancel()
conn.close()
