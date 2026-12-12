import json
import os

import pika

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()
# TODO 1: put the channel in confirm mode.

nacked = 0
for n in range(1, 31):
    props = pika.BasicProperties(message_id=f"ord-{n}", delivery_mode=2, content_type="application/json")
    body = json.dumps({"id": f"ord-{n}"}).encode()
    # TODO 2: in confirm mode a refused publish raises pika.exceptions.NackError.
    # Count it and republish the order to the "overflow" queue.
    channel.basic_publish(exchange="", routing_key="orders", body=body, properties=props)
print(f"nacked: {nacked}")
connection.close()
