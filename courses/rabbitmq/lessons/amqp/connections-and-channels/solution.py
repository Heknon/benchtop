import os

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])
connection = pika.BlockingConnection(params)
channel = connection.channel()

for i in range(200):
    channel.basic_publish(exchange="", routing_key="work", body=f"task {i}".encode())
print("published 200")
connection.close()
