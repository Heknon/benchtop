import os

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])

for i in range(200):
    # TODO: this opens a connection (and a channel) for every message.
    connection = pika.BlockingConnection(params)
    channel = connection.channel()
    channel.basic_publish(exchange="", routing_key="work", body=f"task {i}".encode())
    connection.close()
print("published 200")
