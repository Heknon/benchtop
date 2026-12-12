import json
import os

import pika

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()
channel.confirm_delivery()

channel.queue_declare("payments", durable=True)

for n in range(1, 26):
    body = json.dumps({"id": f"pay-{n}", "amount": n * 10}).encode()
    props = pika.BasicProperties(message_id=f"pay-{n}", content_type="application/json", delivery_mode=pika.DeliveryMode.Persistent)
    channel.basic_publish(exchange="", routing_key="payments", body=body, properties=props)
print("published 25")
connection.close()
