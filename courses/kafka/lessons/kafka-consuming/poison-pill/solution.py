import json
import time

from confluent_kafka import DeserializingConsumer, Producer
from confluent_kafka.error import ValueDeserializationError

import kafkalab


def order_from_json(value, ctx):
    return json.loads(value)


consumer = DeserializingConsumer(kafkalab.client_config(
    group_id=kafkalab.group("payments"),
    auto_offset_reset="earliest",
    enable_auto_commit=False,
    value_deserializer=order_from_json,
))
dlt = Producer(kafkalab.client_config(acks="all"))
consumer.subscribe([kafkalab.topic("orders")])

started, last = time.time(), None
try:
    while time.time() - (last or started) < (4 if last else 20):
        try:
            msg = consumer.poll(0.5)
        except ValueDeserializationError as e:
            # Park the record, with what went wrong and where it came from, and move on.
            bad = e.kafka_message
            dlt.produce(kafkalab.topic("orders-dlt"), key=bad.key(), value=bad.value(), headers=[
                ("error", str(e.exception)[:200]),
                ("source", f"{bad.topic()}/{bad.partition()}/{bad.offset()}"),
            ])
            dlt.flush(10)  # the record is safe in the DLT before we commit past it
            consumer.commit(message=bad, asynchronous=False)
            print(f"parked offset {bad.offset()}: {e.exception}")
            last = time.time()
            continue
        if msg is None:
            continue
        last = time.time()
        order = msg.value()
        kafkalab.sink({"order_id": order["order_id"], "amount": order["amount"]})
        consumer.commit(message=msg, asynchronous=False)
finally:
    consumer.close()
