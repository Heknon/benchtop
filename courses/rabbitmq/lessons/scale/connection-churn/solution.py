import json
import os

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])

# One connection and one channel for the life of the process.
connection = pika.BlockingConnection(params)
channel = connection.channel()
channel.queue_declare(queue="events", durable=True)


def publish_event(i: int) -> None:
    channel.basic_publish("", "events", json.dumps({"seq": i}).encode(), pika.BasicProperties(delivery_mode=2))


for i in range(1, 2001):
    publish_event(i)
connection.close()
print("published 2000 events")
