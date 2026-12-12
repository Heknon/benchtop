# valid alternative: omits isolation.level; librdkafka (unlike the Java client) defaults to read_committed, so aborted records are skipped
import json

from confluent_kafka import Consumer, KafkaException

import kafkalab

# Settings copied from the Java service this replaces.
consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("ledger"),
    auto_offset_reset="earliest",
    enable_auto_commit=False,
))
consumer.subscribe([kafkalab.topic("payments")])

idle = 0
try:
    while idle < 8:
        msg = consumer.poll(0.5)
        if msg is None:
            idle += 1
            continue
        if msg.error():
            raise KafkaException(msg.error())
        idle = 0
        payment = json.loads(msg.value())
        kafkalab.sink({"payment_id": payment["payment_id"], "amount": payment["amount"], "offset": msg.offset()})
        consumer.commit(message=msg, asynchronous=False)
finally:
    consumer.close()
