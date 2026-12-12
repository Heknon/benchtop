import os

import pika

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()

try:
    channel.queue_declare("legacy", passive=True)  # does it exist?
except pika.exceptions.ChannelClosedByBroker as e:
    print("legacy doesn't exist yet:", e)
    # TODO 1: the broker closed this channel. Calls on it now fail.
    channel.queue_declare("legacy", durable=True)

# TODO 2: "orders" already exists with x-max-length 1000.
channel.queue_declare("orders", durable=True)

for n in range(20):
    channel.basic_publish("", "orders", f"order {n}".encode())
for n in range(5):
    channel.basic_publish("", "legacy", f"legacy {n}".encode())
print("published")
connection.close()
