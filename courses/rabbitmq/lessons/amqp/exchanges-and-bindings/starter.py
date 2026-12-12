import os

import pika

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()

# TODO 1: declare a durable direct exchange named "events".
# TODO 2: declare durable queues "invoices" and "emails".
# TODO 3: bind them so invoices gets "invoice", emails gets "invoice" and "signup".

events = ["invoice"] * 5 + ["signup"] * 3 + ["refund"] * 2
for i, key in enumerate(events):
    # TODO 4: publish to the "events" exchange instead of the default one.
    channel.basic_publish(exchange="", routing_key=key, body=f"{key} #{i}".encode())
print(f"published {len(events)} events")
connection.close()
