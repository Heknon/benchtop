import os
import time

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])
connection = pika.BlockingConnection(params)
channel = connection.channel()

# TODO: declare `reminders.dlx` (fanout) and `reminders.expired`, and bind them.

# TODO: give `reminders` a 2-second message TTL and the dead-letter exchange.
channel.queue_declare(queue="reminders", durable=True)

for i in range(5):
    channel.basic_publish(exchange="", routing_key="reminders", body=f"reminder {i}".encode())
print("published 5 reminders")

# TODO: this queue should delete itself after 3 seconds unused.
channel.queue_declare(queue="session-tmp")

time.sleep(4)
connection.close()
