import json
import time

from confluent_kafka import Consumer, KafkaException, Producer

import kafkalab

consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("invoicer"),
    auto_offset_reset="earliest",
    session_timeout_ms=6000,    # a killed member leaves the group after 6 s
    enable_auto_commit=False,
))
producer = Producer(kafkalab.client_config(enable_idempotence=True))
consumer.subscribe([kafkalab.topic("orders")])
kafkalab.sink({"event": "start"})


def invoice(order):
    kafkalab.work(10)
    return {"order_id": order["order_id"], "net": order["net"], "total": round(order["net"] * 1.2, 2)}


pending = 0
started, last = time.time(), None
try:
    while time.time() - (last or started) < (5 if last else 40):
        msg = consumer.poll(0.2)
        if msg is None:
            continue
        if msg.error():
            raise KafkaException(msg.error())
        last = time.time()
        producer.produce(kafkalab.topic("invoices"), key=msg.key(),
                         value=json.dumps(invoice(json.loads(msg.value()))))
        pending += 1
        if pending >= 50:
            # TODO: the invoices and this commit are separate writes; a kill between them
            # writes those invoices again after the restart. Make them one transaction.
            producer.flush(30)
            consumer.commit(asynchronous=False)
            pending = 0
    producer.flush(30)
    if pending:
        consumer.commit(asynchronous=False)
finally:
    consumer.close()
