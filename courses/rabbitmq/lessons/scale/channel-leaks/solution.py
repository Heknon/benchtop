import json
import os

import pika

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
# One channel, created once, used by every request.
channel = connection.channel()
channel.queue_declare(queue="audit", durable=True)


def handle_request(request_id: int) -> None:
    event = {"request": request_id, "action": "viewed-order"}
    channel.basic_publish("", "audit", json.dumps(event).encode())


for request_id in range(1, 3001):
    handle_request(request_id)
connection.close()
print("handled 3000 requests")
