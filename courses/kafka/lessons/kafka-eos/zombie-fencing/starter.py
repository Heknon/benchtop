import json
import os
import time

from confluent_kafka import Consumer, KafkaException, Producer

import kafkalab

pod = os.environ.get("KAFKALAB_INSTANCE", "1")
consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("invoicer"),
    auto_offset_reset="earliest",
    enable_auto_commit=False,
    isolation_level="read_committed",
    session_timeout_ms=10000,
))
# Both pods were deployed as slot "a" by mistake, so they share one transactional id.
producer = Producer(kafkalab.client_config(transactional_id=kafkalab.PREFIX + "invoicer-a"))
producer.init_transactions(30)
print(f"pod {pod}: transactions initialised")

pending = 0


def commit_batch():
    global pending
    if pending:
        positions = [tp for tp in consumer.position(consumer.assignment()) if tp.offset >= 0]
        producer.send_offsets_to_transaction(positions, consumer.consumer_group_metadata(), 30)
        producer.commit_transaction(30)
        pending = 0


def on_revoke(c, partitions):
    commit_batch()   # finish the batch before the partitions go to someone else


consumer.subscribe([kafkalab.topic("orders")], on_revoke=on_revoke)

opened = 0.0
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
            order = json.loads(msg.value())
            kafkalab.work(20)
            producer.produce(kafkalab.topic("invoices"), key=msg.key(), value=json.dumps(
                {"order_id": order["order_id"], "total": round(order["net"] * 1.2, 2), "pod": pod}))
            pending += 1
        if pending and (pending >= 25 or time.time() - opened > 0.5 or msg is None):
            commit_batch()
except KafkaException as e:
    # TODO: what does this error mean, and is it safe to carry on after it?
    print(f"pod {pod}: producer error, carrying on: {e}")
    producer = Producer(kafkalab.client_config(transactional_id=kafkalab.PREFIX + f"invoicer-{time.time_ns()}"))
    producer.init_transactions(30)
    pending = 0
    while time.time() - last < 5:
        msg = consumer.poll(0.2)
        if msg is None:
            continue
        last = time.time()
        if pending == 0:
            producer.begin_transaction()
        order = json.loads(msg.value())
        kafkalab.work(20)
        producer.produce(kafkalab.topic("invoices"), key=msg.key(), value=json.dumps(
            {"order_id": order["order_id"], "total": round(order["net"] * 1.2, 2), "pod": pod}))
        pending += 1
        if pending >= 25:
            commit_batch()
    commit_batch()
consumer.close()
