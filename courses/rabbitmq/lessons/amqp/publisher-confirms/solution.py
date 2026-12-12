import json
import os

import pika

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()
channel.confirm_delivery()

nacked = 0
for n in range(1, 31):
    props = pika.BasicProperties(message_id=f"ord-{n}", delivery_mode=2, content_type="application/json")
    body = json.dumps({"id": f"ord-{n}"}).encode()
    try:
        channel.basic_publish(exchange="", routing_key="orders", body=body, properties=props)
    except pika.exceptions.NackError:
        nacked += 1
        channel.basic_publish(exchange="", routing_key="overflow", body=body, properties=props)
print(f"nacked: {nacked}")
connection.close()
