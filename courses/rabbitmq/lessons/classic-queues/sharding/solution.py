import os

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])
conn = pika.BlockingConnection(params)
ch = conn.channel()

ch.exchange_declare("orders", exchange_type="x-consistent-hash", durable=True)
for n in range(1, 5):
    ch.queue_declare(f"orders.{n}", durable=True)
    ch.queue_bind(f"orders.{n}", "orders", routing_key="1")  # equal weights

for i in range(4000):
    customer = i % 400
    body = f'{{"order": {i}, "customer": {customer}}}'
    ch.basic_publish("orders", f"customer-{customer}", body.encode())

conn.close()
print("published 4000 orders")
