import json
import os
import time
import urllib.request

import pika

LEDGER = os.environ["LEDGER_URL"] + "/apply"
CREDS = pika.PlainCredentials(os.environ["AMQP_USER"], os.environ["AMQP_PASSWORD"])
NODES = [pika.ConnectionParameters(n.split(":")[0], int(n.split(":")[1]), os.environ["RUN_VHOST"], CREDS,
                                   heartbeat=10, connection_attempts=2, retry_delay=0.5)
         for n in os.environ["AMQP_NODES"].split(",")]


def process(task: dict) -> None:
    req = urllib.request.Request(LEDGER, data=json.dumps({"id": task["id"]}).encode(),
                                 headers={"content-type": "application/json"}, method="POST")
    urllib.request.urlopen(req).read()


def consume_until_idle() -> None:
    """One connection's worth of work. Returns when idle; raises if the connection drops."""
    conn = pika.BlockingConnection(NODES)  # tries each node in turn
    try:
        ch = conn.channel()
        ch.queue_declare("tasks", durable=True)  # redeclare everything we rely on
        ch.basic_qos(prefetch_count=10)
        print("connected to", conn._impl.params.host)
        for method, props, body in ch.consume("tasks", inactivity_timeout=6):
            if method is None:
                return
            task = json.loads(body)
            process(task)
            ch.basic_ack(method.delivery_tag)
            print("done", task["id"], "(redelivered)" if method.redelivered else "")
    finally:
        if conn.is_open:
            conn.close()


while True:
    try:
        consume_until_idle()
        break  # quiet for 6 s while connected: finished
    except (pika.exceptions.AMQPConnectionError, pika.exceptions.AMQPChannelError) as e:
        print("connection lost:", type(e).__name__, "- reconnecting")
        time.sleep(0.5)
