# commits offsets with the consumer after the transaction instead of send_offsets_to_transaction: a crash between them duplicates output
import json
import time

from confluent_kafka import Consumer, KafkaException, Producer

import kafkalab

consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("invoicer"),
    auto_offset_reset="earliest",
    session_timeout_ms=6000,           # a killed member leaves the group after 6 s
    enable_auto_commit=False,          # offsets go into the transaction instead
    isolation_level="read_committed",
))
producer = Producer(kafkalab.client_config(transactional_id=kafkalab.PREFIX + "invoicer"))
producer.init_transactions(30)         # aborts whatever the killed instance left open
consumer.subscribe([kafkalab.topic("orders")])
kafkalab.sink({"event": "start"})


def invoice(order):
    kafkalab.work(10)
    return {"order_id": order["order_id"], "net": order["net"], "total": round(order["net"] * 1.2, 2)}


pending, opened = 0, None
started, last = time.time(), None
try:
    while time.time() - (last or started) < (5 if last else 40):
        msg = consumer.poll(0.2)
        if msg is not None and msg.error():
            raise KafkaException(msg.error())
        if msg is not None:
            last = time.time()
            if pending == 0:
                producer.begin_transaction()
                opened = time.time()
            producer.produce(kafkalab.topic("invoices"), key=msg.key(),
                             value=json.dumps(invoice(json.loads(msg.value()))))
            pending += 1
        if pending and (pending >= 50 or time.time() - opened > 1 or msg is None):
            # The consumer's next positions are committed by the same transaction as the output.
            producer.commit_transaction(30)
            kafkalab.work(200)   # anything that takes time between the two commits
            consumer.commit(asynchronous=False)
            pending = 0
finally:
    consumer.close()
