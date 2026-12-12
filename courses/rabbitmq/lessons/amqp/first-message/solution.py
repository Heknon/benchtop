import os

import pika

params = pika.URLParameters(os.environ["AMQP_URL"])
connection = pika.BlockingConnection(params)
channel = connection.channel()

channel.queue_declare(queue="hello", durable=True)

for i in range(10):
    channel.basic_publish(exchange="", routing_key="hello", body=f"message {i}".encode())
print("published 10")

received = 0


def on_message(ch, method, properties, body):
    global received
    received += 1
    print("got", body.decode())
    ch.basic_ack(delivery_tag=method.delivery_tag)
    if received == 10:
        ch.stop_consuming()


channel.basic_consume(queue="hello", on_message_callback=on_message)
channel.start_consuming()
connection.close()
