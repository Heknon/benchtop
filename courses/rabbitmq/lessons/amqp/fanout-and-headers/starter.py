import os

import pika

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()

# The lab declared the queues audit, cache, pdf-eu and urgent.
# TODO 1: declare a fanout exchange "broadcast" and bind audit and cache to it.
# TODO 2: declare a headers exchange "docs" and bind pdf-eu (x-match all) and urgent (x-match any).

for i, key in enumerate(["reload", "invalidate", "", "anything"]):
    channel.basic_publish("broadcast", key, f"broadcast {i}".encode())

docs = [
    {"format": "pdf", "region": "eu"},
    {"format": "pdf", "region": "us", "priority": "high"},
    {"format": "csv", "region": "eu", "sla": "gold"},
    {"format": "pdf", "region": "eu", "priority": "low"},
    {"format": "pdf", "region": "ap", "sla": "gold"},
]
for i, headers in enumerate(docs):
    channel.basic_publish("docs", "", f"doc {i}".encode(), pika.BasicProperties(headers=headers))
print("published")
connection.close()
