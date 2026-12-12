import json
import os
import time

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
    props = pika.BasicProperties(
        message_id=f"ord-{order['n']}",
        content_type="application/json",
        timestamp=int(time.time()),
        headers={"tenant": order["tenant"]},
        delivery_mode=pika.DeliveryMode.Persistent,
    )
    channel.basic_publish(exchange="", routing_key="orders", body=json.dumps(order).encode(), properties=props)
print(f"published {len(orders)} orders")
connection.close()
