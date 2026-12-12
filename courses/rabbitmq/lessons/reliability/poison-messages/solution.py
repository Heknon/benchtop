import json
import os
import urllib.error
import urllib.request

import pika

LEDGER = os.environ["LEDGER_URL"] + "/apply"
MAX_ATTEMPTS = 3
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
    attempts = int((props.headers or {}).get("x-attempts", 0)) + 1
    try:
        apply(payment)
        print("applied", payment["id"])
    except urllib.error.HTTPError as e:
        headers = dict(props.headers or {}, **{"x-attempts": attempts, "x-last-error": str(e.code)})
        retry = pika.BasicProperties(content_type=props.content_type, message_id=props.message_id,
                                     delivery_mode=props.delivery_mode, headers=headers)
        target = "payments.parking" if attempts >= MAX_ATTEMPTS else "payments"
        ch.basic_publish("", target, body, retry)
        print(f"failed {payment['id']} (attempt {attempts}, HTTP {e.code}) -> {target}")
    ch.basic_ack(method.delivery_tag)  # handled: applied, retried or parked

ch.cancel()
conn.close()
