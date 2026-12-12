import json
import os
import time
import urllib.error
import urllib.request

import pika

LEDGER = os.environ["LEDGER_URL"]
BATCH = 10  # ack every 10 messages, for throughput


def apply(invoice: dict) -> None:
    """Send the invoice. Not idempotent: every call sends one."""
    req = urllib.request.Request(f"{LEDGER}/apply", data=json.dumps({"id": invoice["id"]}).encode(),
                                 headers={"content-type": "application/json"}, method="POST")
    urllib.request.urlopen(req).read()


def already_applied(key: str) -> bool:
    try:
        urllib.request.urlopen(f"{LEDGER}/kv/{key}").read()
        return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def remember(key: str) -> None:
    req = urllib.request.Request(f"{LEDGER}/kv/{key}", data=b"1", method="PUT")
    urllib.request.urlopen(req).read()


def consume_until_idle() -> bool:
    """Consume until the queue is quiet for 3 s. Returns False if the connection dropped."""
    conn = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
    try:
        ch = conn.channel()
        ch.basic_qos(prefetch_count=BATCH * 2)
        pending = 0
        for method, props, body in ch.consume("invoices", inactivity_timeout=3):
            if method is None:
                if pending:
                    ch.basic_ack(last, multiple=True)
                return True
            invoice = json.loads(body)
            if already_applied(invoice["id"]):
                print("skip duplicate", invoice["id"])
            else:
                apply(invoice)
                remember(invoice["id"])
                print("sent", invoice["id"], "(redelivered)" if method.redelivered else "")
            last, pending = method.delivery_tag, pending + 1
            if pending == BATCH:
                ch.basic_ack(last, multiple=True)
                pending = 0
    except pika.exceptions.AMQPError as e:
        print("connection lost:", type(e).__name__)
        return False
    finally:
        if conn.is_open:
            conn.close()


while not consume_until_idle():
    time.sleep(0.5)  # reconnect
