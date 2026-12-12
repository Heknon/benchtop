import json
import os

import pika

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()

orders = [
    {"n": 1, "tenant": "shop-eu", "amount": 120},
    {"n": 2, "tenant": "shop-us", "amount": 75},
    {"n": 3, "tenant": "shop-eu", "amount": 9},
    {"n": 4, "tenant": "shop-eu", "amount": 410},
    {"n": 5, "tenant": "shop-us", "amount": 33},
]
for order in orders:
    # TODO: add properties: message_id "ord-<n>", content_type, timestamp,
    # a "tenant" header and delivery_mode 2.
    channel.basic_publish(exchange="", routing_key="orders", body=json.dumps(order).encode())
print(f"published {len(orders)} orders")
connection.close()
