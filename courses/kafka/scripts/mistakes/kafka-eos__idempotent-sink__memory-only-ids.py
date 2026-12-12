# remembers processed ids only in memory: after a restart the redelivered events are stored again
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

# The sink stands in for a table with a unique key on event_id. Load the keys it already holds,
# so a replayed or duplicated event changes nothing.
stored = set()  # only what this start has stored
print(f"starting with {len(stored)} event(s) already stored")


def store(event):
    """Insert the event once; a second insert with the same event_id does nothing."""
    if event["event_id"] in stored:
        return False
    kafkalab.sink({"event_id": event["event_id"], "account": event["account"], "amount": event["amount"]})
    stored.add(event["event_id"])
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
