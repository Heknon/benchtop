import os

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])
conn = pika.BlockingConnection(params)
ch = conn.channel()

# TODO: make `orders` an x-consistent-hash exchange
ch.exchange_declare("orders", exchange_type="direct", durable=True)

# TODO: four queues, orders.1 .. orders.4, each bound with weight "1"
ch.queue_declare("orders.1", durable=True)
ch.queue_bind("orders.1", "orders", routing_key="orders")

for i in range(4000):
    customer = i % 400
    body = f'{{"order": {i}, "customer": {customer}}}'
    # TODO: route by customer id
    ch.basic_publish("orders", "orders", body.encode())

conn.close()
print("published 4000 orders")
