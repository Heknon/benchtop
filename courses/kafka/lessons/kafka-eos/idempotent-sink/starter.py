import json
import time

from confluent_kafka import Consumer

import kafkalab

consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("ledger"),
    auto_offset_reset="earliest",
    session_timeout_ms=6000,    # a killed member leaves the group after 6 s
    enable_auto_commit=False,
))
consumer.subscribe([kafkalab.topic("payments")])



def store(event):
    """Insert the event into the sink. Returns False if it was already there."""
    # TODO: a replayed or duplicated event is inserted a second time. Make this a no-op for an
    # event_id the sink already holds (kafkalab.sink_rows() returns what is stored).
    kafkalab.sink({"event_id": event["event_id"], "account": event["account"], "amount": event["amount"]})
    return True


skipped, since_commit = 0, 0
started, last = time.time(), None
try:
    while time.time() - (last or started) < (5 if last else 40):
        msg = consumer.poll(0.5)
        if msg is None:
            continue
        if msg.error():
            raise RuntimeError(msg.error())
        last = time.time()
        if not store(json.loads(msg.value())):
            skipped += 1
        kafkalab.work(10)
        since_commit += 1
        if since_commit >= 100:          # commit every 100 records: a crash replays up to 99
            consumer.commit(asynchronous=False)
            since_commit = 0
    if since_commit:
        consumer.commit(asynchronous=False)
finally:
    print(f"skipped {skipped} event(s) already stored")
    consumer.close()
