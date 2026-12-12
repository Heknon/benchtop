import json
import os
import urllib.request

import pika

LEDGER = os.environ["LEDGER_URL"] + "/apply"
conn = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
ch = conn.channel()
# One message at a time: each is delivered just before we start on it, so its
# 3 s timeout covers only its own 1.2 s of work.
ch.basic_qos(prefetch_count=1)


def generate(report: dict) -> None:
    """Slow: about 1.2 s per report."""
    req = urllib.request.Request(LEDGER, data=json.dumps({"id": report["id"]}).encode(),
                                 headers={"content-type": "application/json"}, method="POST")
    urllib.request.urlopen(req).read()


for method, props, body in ch.consume("reports", inactivity_timeout=3):
    if method is None:
        break
    report = json.loads(body)
    generate(report)
    ch.basic_ack(method.delivery_tag)
    print("generated", report["id"])

ch.cancel()
conn.close()
