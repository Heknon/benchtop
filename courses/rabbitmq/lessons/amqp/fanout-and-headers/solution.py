import os

import pika

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()

# The lab declared the queues audit, cache, pdf-eu and urgent.
channel.exchange_declare("broadcast", exchange_type="fanout")
channel.queue_bind("audit", "broadcast")
channel.queue_bind("cache", "broadcast")

channel.exchange_declare("docs", exchange_type="headers")
channel.queue_bind("pdf-eu", "docs", arguments={"x-match": "all", "format": "pdf", "region": "eu"})
channel.queue_bind("urgent", "docs", arguments={"x-match": "any", "priority": "high", "sla": "gold"})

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
