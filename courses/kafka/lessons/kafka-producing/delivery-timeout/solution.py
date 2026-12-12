import json
import time

from confluent_kafka import KafkaError, Producer

import kafkalab

TOPIC = kafkalab.topic("events")

# The service promises to confirm each event within 2 s, so delivery gives up after 2 s.
producer = Producer(kafkalab.client_config(acks="all", delivery_timeout_ms=2000, request_timeout_ms=1000))
replay = []


def on_delivery(err, msg):
    if err is None:
        return
    record = json.loads(msg.value())
    print(f"seq {record['seq']}: {err.name()}")
    if err.code() == KafkaError._MSG_TIMED_OUT:
        kafkalab.sink(record)  # the durable replay log: survives a crash of this process
        replay.append(record)


for seq in range(30):
    producer.produce(TOPIC, value=json.dumps({"seq": seq, "pad": "x" * 200}), on_delivery=on_delivery)
    producer.poll(0)
    time.sleep(0.4)
producer.flush(30)

# Replay what timed out, until it is all delivered (a timed-out record may still have
# been stored, so a replay can duplicate it: consumers dedupe by seq).
for attempt in range(5):
    if not replay:
        break
    batch, replay = replay, []
    print(f"replaying {len(batch)} records")
    time.sleep(2)
    for record in batch:
        producer.produce(TOPIC, value=json.dumps(record), on_delivery=on_delivery)
    producer.flush(30)
print(json.dumps({"left_to_replay": len(replay)}))
