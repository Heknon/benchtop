import json
import os
import urllib.error
import urllib.request

import pika

LEDGER = os.environ["LEDGER_URL"] + "/apply"
conn = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
ch = conn.channel()
ch.basic_qos(prefetch_count=10)

# TODO: declare `work.retry`: a 1 s message TTL, dead-lettering back to `work`
#       through the default exchange.


def apply(job: dict) -> None:
    req = urllib.request.Request(LEDGER, data=json.dumps({"id": job["id"]}).encode(),
                                 headers={"content-type": "application/json"}, method="POST")
    urllib.request.urlopen(req).read()


for method, props, body in ch.consume("work", inactivity_timeout=4):
    if method is None:
        break
    job = json.loads(body)
    try:
        apply(job)
        print("applied", job["id"])
        ch.basic_ack(method.delivery_tag)
    except urllib.error.HTTPError as e:
        print("failed", job["id"], e.code)
        # TODO: retry 503s through `work.retry` (at most 3 attempts in all);
        #       park 422s and jobs out of attempts in `work.parked`.
        ch.basic_nack(method.delivery_tag, requeue=True)

ch.cancel()
conn.close()
