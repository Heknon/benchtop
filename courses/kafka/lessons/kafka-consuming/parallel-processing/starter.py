import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

from confluent_kafka import Consumer, KafkaException

import kafkalab

TOPIC = kafkalab.topic("events")
ATTEMPT = os.environ.get("KAFKALAB_ATTEMPT", "1")

consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("ledger"),
    auto_offset_reset="earliest",
    session_timeout_ms=6000,
    # TODO: auto-commit commits what poll() returned, not what the pool finished
))


def process(value: bytes) -> None:
    event = json.loads(value)
    kafkalab.work(20 + event["id"] * 37 % 60)
    kafkalab.sink({"id": event["id"], "account": event["account"], "seq": event["seq"],
                   "stream": f"{event['account']}/{ATTEMPT}"})


# TODO: eight threads take records in any order; an account's events must stay in order
pool = ThreadPoolExecutor(8)
consumer.subscribe([TOPIC])
started, last = time.time(), None
try:
    while time.time() - (last or started) < (5 if last else 30):
        msg = consumer.poll(0.1)
        if msg is None:
            continue
        if msg.error():
            raise KafkaException(msg.error())
        last = time.time()
        pool.submit(process, msg.value())
    pool.shutdown(wait=True)
finally:
    consumer.close()
