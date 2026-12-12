import os

import pika

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()
channel.confirm_delivery()

channel.exchange_declare("orders.unrouted", exchange_type="fanout", durable=True)
channel.queue_declare("unrouted", durable=True)
channel.queue_bind("unrouted", "orders.unrouted")
channel.exchange_declare("orders", exchange_type="direct", durable=True,
                         arguments={"alternate-exchange": "orders.unrouted"})
channel.queue_declare("known", durable=True)
channel.queue_bind("known", "orders", routing_key="eu")
channel.queue_bind("known", "orders", routing_key="us")

regions = ["eu", "us", "ap", "eu", "us", "latam", "eu", "us", "ap", "eu", "latam", "us"]
for n, region in enumerate(regions, 1):
    channel.basic_publish("orders", region, f"order {n} for {region}".encode(),
                          pika.BasicProperties(message_id=f"ord-{n}", delivery_mode=2))
print("published", len(regions), "- every publish was confirmed")
connection.close()
