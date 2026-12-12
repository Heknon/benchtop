import json
import os

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])
connection = pika.BlockingConnection(params)
channel = connection.channel()

# TODO: declare a fanout exchange `orders.dlx`, a durable queue `orders.dead`,
#       and bind the queue to the exchange.

# TODO: give `orders` a dead-letter exchange.
channel.queue_declare(queue="orders", durable=True)
print("waiting for orders ...")

# The lab publishes 20 orders three seconds after start. Stop after 5 s of silence.
for method, properties, body in channel.consume("orders", inactivity_timeout=5):
    if method is None:
        break
    order = json.loads(body)
    if order["qty"] < 1:
        print("invalid", order["id"])
        # TODO: this drops the message for good. Send it to the DLX instead.
        channel.basic_ack(method.delivery_tag)
    else:
        print("ok", order["id"])
        channel.basic_ack(method.delivery_tag)

channel.cancel()
connection.close()
