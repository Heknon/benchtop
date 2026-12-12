import json
import os
import urllib.request

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])
LEDGER = os.environ["LEDGER_URL"]


def send_invoice(invoice: dict) -> None:
    """The side effect: the ledger records every invoice sent."""
    body = json.dumps({"id": invoice["id"], "seq": invoice["seq"]}).encode()
    req = urllib.request.Request(f"{LEDGER}/apply", data=body, headers={"content-type": "application/json"}, method="POST")
    urllib.request.urlopen(req, timeout=10).read()


def worker(name: str, crash_after: int | None = None) -> None:
    connection = pika.BlockingConnection(params)
    channel = connection.channel()
    done = 0
    # TODO: auto_ack=True loses whatever was delivered but not yet processed.
    # Consume with manual acks and ack each message after send_invoice() returns.
    for method, properties, body in channel.consume("invoices", auto_ack=True, inactivity_timeout=2):
        if method is None:  # nothing for 2 s: the queue is drained
            break
        if done == crash_after:
            print(f"{name} crashed after {done} invoices")
            break  # the process dies here: no more acks, the connection drops
        send_invoice(json.loads(body))
        done += 1
    connection.close()
    print(f"{name} sent {done}")


worker("worker-1", crash_after=10)
worker("worker-2")
