import json
import os

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])

setup = pika.BlockingConnection(params)
setup.channel().queue_declare(queue="events", durable=True)
setup.close()


def publish_event(i: int) -> None:
    # TODO: this opens (and closes) a connection for every single event.
    # Open one connection and one channel outside this function and reuse them.
    connection = pika.BlockingConnection(params)
    channel = connection.channel()
    channel.basic_publish("", "events", json.dumps({"seq": i}).encode(), pika.BasicProperties(delivery_mode=2))
    connection.close()


for i in range(1, 2001):
    publish_event(i)
print("published 2000 events")
