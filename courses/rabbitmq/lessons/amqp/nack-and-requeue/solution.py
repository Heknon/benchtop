import json
import os
import time
import urllib.error
import urllib.request

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])
LEDGER = os.environ["LEDGER_URL"]


class Malformed(Exception):
    """Retrying will never help."""


class Unavailable(Exception):
    """The provider failed this time; it may work later."""


def charge(payment: dict) -> None:
    if not isinstance(payment.get("amount"), (int, float)) and not str(payment.get("amount")).isdigit():
        raise Malformed(f"{payment['id']}: amount {payment['amount']!r} is not a number")
    body = json.dumps({"id": payment["id"], "seq": payment["seq"]}).encode()
    req = urllib.request.Request(f"{LEDGER}/apply", data=body, headers={"content-type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except urllib.error.HTTPError as e:
        raise Unavailable(f"{payment['id']}: provider answered {e.code}")


connection = pika.BlockingConnection(params)
channel = connection.channel()
channel.basic_qos(prefetch_count=10)
started = time.time()
for method, properties, body in channel.consume("payments", inactivity_timeout=2):
    if method is None or time.time() - started > 15:
        break
    try:
        charge(json.loads(body))
        channel.basic_ack(method.delivery_tag)
    except Malformed as e:
        print("rejecting:", e)
        channel.basic_reject(method.delivery_tag, requeue=False)
    except Unavailable as e:
        print("will retry:", e)
        time.sleep(0.5)
        channel.basic_nack(method.delivery_tag, requeue=True)
connection.close()
print("done")
