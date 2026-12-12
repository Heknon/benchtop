import os

import pika

# AMQP_URL points at a vhost of your own on the lab's cluster.
params = pika.URLParameters(os.environ["AMQP_URL"])
connection = pika.BlockingConnection(params)
channel = connection.channel()

# TODO 1: Declare a durable queue named "hello".

# TODO 2: Publish ten messages to it through the default exchange.

# TODO 3: Consume all ten, ack each one, then stop.

connection.close()
