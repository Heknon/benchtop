import json
import os

import pika

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()
channel.confirm_delivery()

# TODO 1: this queue disappears when its node restarts.
channel.queue_declare("payments")

for n in range(1, 26):
    body = json.dumps({"id": f"pay-{n}", "amount": n * 10}).encode()
    # TODO 2: these messages are transient: lost on a restart even in a durable queue.
    props = pika.BasicProperties(message_id=f"pay-{n}", content_type="application/json")
    channel.basic_publish(exchange="", routing_key="payments", body=body, properties=props)
print("published 25")
connection.close()
