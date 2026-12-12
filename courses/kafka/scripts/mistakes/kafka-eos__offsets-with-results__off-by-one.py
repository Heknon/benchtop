# resumes at the stored offset instead of offset + 1: the last processed record is processed again
import json
import time

from confluent_kafka import OFFSET_BEGINNING, Consumer

import kafkalab

TOPIC = kafkalab.topic("orders")


def on_assign(consumer, partitions):
    # The sink is the source of truth: resume each partition after the last offset stored there.
    done = {}
    for row in kafkalab.sink_rows():
        if row["topic"] == TOPIC:
            done[row["partition"]] = max(done.get(row["partition"], -1), row["offset"])
    for tp in partitions:
        tp.offset = done[tp.partition] if tp.partition in done else OFFSET_BEGINNING
        print(f"partition {tp.partition}: starting at {'the beginning' if tp.offset < 0 else tp.offset}")
    consumer.assign(partitions)


consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("billing"),
    session_timeout_ms=6000,       # a killed member leaves the group after 6 s
    enable_auto_commit=False,      # the group's committed offsets are not used at all
))
consumer.subscribe([TOPIC], on_assign=on_assign)

started, last = time.time(), None
try:
    while time.time() - (last or started) < (5 if last else 40):
        msg = consumer.poll(0.5)
        if msg is None:
            continue
        if msg.error():
            raise RuntimeError(msg.error())
        last = time.time()
        order = json.loads(msg.value())
        kafkalab.work(15)
        # One write holds the result and the position it came from: they succeed or fail together.
        kafkalab.sink({"order_id": order["order_id"], "total": order["total"],
                       "topic": msg.topic(), "partition": msg.partition(), "offset": msg.offset()})
finally:
    consumer.close()
