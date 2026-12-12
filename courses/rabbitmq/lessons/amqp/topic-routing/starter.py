import os

import pika

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()

# The lab declared the topic exchange "logs" and the queues eu-all, errors, billing.
# TODO: fix these binding keys.
channel.queue_bind("eu-all", "logs", routing_key="eu.*")
channel.queue_bind("errors", "logs", routing_key="*.error")
channel.queue_bind("billing", "logs", routing_key="*.billing.*")

keys = [
    "eu.billing.info", "eu.billing.error", "eu.shipping.error", "us.billing.error",
    "us.shipping.info", "us.email.warn", "eu.email.info", "ap.billing.error",
    "eu.billing.debug.trace", "us.shipping.error", "ap.email.error", "eu.shipping.info",
]
for key in keys:
    channel.basic_publish(exchange="logs", routing_key=key, body=key.encode())
print(f"published {len(keys)} events")
connection.close()
