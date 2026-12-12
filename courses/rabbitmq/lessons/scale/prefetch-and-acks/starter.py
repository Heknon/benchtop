import os

import pika

TOTAL = 9_000

connection = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
channel = connection.channel()
channel.queue_declare(queue="work", durable=True)  # the lab has already filled it with 9,000 jobs

# TODO: a prefetch of 1 means the broker sends one message, then waits for its ack.
channel.basic_qos(prefetch_count=1)

done = 0
for method, properties, body in channel.consume("work"):
    done += 1  # "process" the job: nothing to do here, so the broker is the bottleneck
    # TODO: one ack per message is one more frame per message. Ack in batches with multiple=True.
    channel.basic_ack(method.delivery_tag)
    if done == TOTAL:
        break

channel.cancel()
connection.close()
print(f"processed {done}")
