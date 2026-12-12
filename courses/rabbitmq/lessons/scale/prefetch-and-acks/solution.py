import os

import pika

TOTAL = 9_000
PREFETCH = 250
ACK_EVERY = 100

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()
channel.queue_declare(queue="work", durable=True)  # the lab has already filled it with 9,000 jobs

# Up to 250 messages in flight to this consumer: the broker never waits for an ack.
channel.basic_qos(prefetch_count=PREFETCH)

done = 0
last_tag = 0
for method, properties, body in channel.consume("work"):
    done += 1
    last_tag = method.delivery_tag
    # One ack with multiple=True covers every delivery up to this tag.
    if done % ACK_EVERY == 0:
        channel.basic_ack(last_tag, multiple=True)
    if done == TOTAL:
        break

if done % ACK_EVERY:
    channel.basic_ack(last_tag, multiple=True)  # the remainder
channel.cancel()
connection.close()
print(f"processed {done}")
