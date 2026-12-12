import os

import pika

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()

channel.exchange_declare("events", exchange_type="direct", durable=True)
channel.queue_declare("invoices", durable=True)
channel.queue_declare("emails", durable=True)
channel.queue_bind("invoices", "events", routing_key="invoice")
channel.queue_bind("emails", "events", routing_key="invoice")
channel.queue_bind("emails", "events", routing_key="signup")

events = ["invoice"] * 5 + ["signup"] * 3 + ["refund"] * 2
for i, key in enumerate(events):
    channel.basic_publish(exchange="events", routing_key=key, body=f"{key} #{i}".encode())
print(f"published {len(events)} events")
connection.close()
