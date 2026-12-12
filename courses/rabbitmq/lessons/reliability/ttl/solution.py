import os
import time

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])
connection = pika.BlockingConnection(params)
channel = connection.channel()

channel.exchange_declare("reminders.dlx", "fanout", durable=True)
channel.queue_declare(queue="reminders.expired", durable=True)
channel.queue_bind("reminders.expired", "reminders.dlx")

channel.queue_declare(queue="reminders", durable=True,
                      arguments={"x-message-ttl": 2000, "x-dead-letter-exchange": "reminders.dlx"})

for i in range(5):
    channel.basic_publish(exchange="", routing_key="reminders", body=f"reminder {i}".encode())
print("published 5 reminders")

channel.queue_declare(queue="session-tmp", arguments={"x-expires": 3000})

time.sleep(4.5)
connection.close()
