import json

from confluent_kafka import OFFSET_BEGINNING, Consumer

import kafkalab

TOPIC = kafkalab.topic("orders")


def on_assign(consumer, partitions):
    # The sink is the source of truth: resume each partition after the last offset stored there.
    last = {}
    for row in kafkalab.sink_rows():
        if row["topic"] == TOPIC:
            last[row["partition"]] = max(last.get(row["partition"], -1), row["offset"])
    for tp in partitions:
        tp.offset = last[tp.partition] + 1 if tp.partition in last else OFFSET_BEGINNING
        print(f"partition {tp.partition}: starting at {'the beginning' if tp.offset < 0 else tp.offset}")
    consumer.assign(partitions)


consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("billing"),
    enable_auto_commit=False,      # the group's committed offsets are not used at all
))
consumer.subscribe([TOPIC], on_assign=on_assign)

idle = 0
try:
    while idle < 10:
        msg = consumer.poll(0.5)
        if msg is None:
            idle += 1
            continue
        if msg.error():
            raise RuntimeError(msg.error())
        idle = 0
        order = json.loads(msg.value())
        kafkalab.work(15)
        # One write holds the result and the position it came from: they succeed or fail together.
        kafkalab.sink({"order_id": order["order_id"], "total": order["total"],
                       "topic": msg.topic(), "partition": msg.partition(), "offset": msg.offset()})
finally:
    consumer.close()
