import json

from confluent_kafka import Consumer

import kafkalab

consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("ledger"),
    auto_offset_reset="earliest",
    enable_auto_commit=False,
))
consumer.subscribe([kafkalab.topic("payments")])

# The sink stands in for a table with a unique key on event_id. Load the keys it already holds,
# so a replayed or duplicated event changes nothing.
stored = {row["event_id"] for row in kafkalab.sink_rows()}
print(f"starting with {len(stored)} event(s) already stored")


def store(event):
    """Insert the event once; a second insert with the same event_id does nothing."""
    if event["event_id"] in stored:
        return False
    kafkalab.sink({"event_id": event["event_id"], "account": event["account"], "amount": event["amount"]})
    stored.add(event["event_id"])
    return True


skipped, since_commit, idle = 0, 0, 0
try:
    while idle < 10:
        msg = consumer.poll(0.5)
        if msg is None:
            idle += 1
            continue
        if msg.error():
            raise RuntimeError(msg.error())
        idle = 0
        if not store(json.loads(msg.value())):
            skipped += 1
        kafkalab.work(10)
        since_commit += 1
        if since_commit >= 100:          # commit every 100 records: a crash replays up to 99
            consumer.commit(asynchronous=False)
            since_commit = 0
    consumer.commit(asynchronous=False)
finally:
    print(f"skipped {skipped} event(s) already stored")
    consumer.close()
