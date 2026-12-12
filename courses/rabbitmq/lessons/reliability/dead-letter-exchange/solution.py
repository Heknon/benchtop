import json
import os

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])
connection = pika.BlockingConnection(params)
channel = connection.channel()

channel.exchange_declare("orders.dlx", "fanout", durable=True)
channel.queue_declare(queue="orders.dead", durable=True)
channel.queue_bind("orders.dead", "orders.dlx")
channel.queue_declare(queue="orders", durable=True, arguments={"x-dead-letter-exchange": "orders.dlx"})
print("waiting for orders ...")

for method, properties, body in channel.consume("orders", inactivity_timeout=5):
    if method is None:
        break
    order = json.loads(body)
    if order["qty"] < 1:
        print("rejected", order["id"])
        channel.basic_reject(method.delivery_tag, requeue=False)
    else:
        print("ok", order["id"])
        channel.basic_ack(method.delivery_tag)

channel.cancel()
connection.close()
