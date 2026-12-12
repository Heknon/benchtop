import json
import time

from confluent_kafka import Producer

import kafkalab

TOPIC = kafkalab.topic("events")

# The service promises to confirm each event within 2 s, so delivery gives up after 2 s.
producer = Producer(kafkalab.client_config(acks="all", delivery_timeout_ms=2000, request_timeout_ms=1000))


def on_delivery(err, msg):
    if err is None:
        return
    record = json.loads(msg.value())
    print(f"seq {record['seq']}: {err.name()}")
    # TODO: a timed-out record is gone unless you keep it. Save it to the replay log
    # (kafkalab.sink) and produce it again once the broker is back.


for seq in range(30):
    producer.produce(TOPIC, value=json.dumps({"seq": seq, "pad": "x" * 200}), on_delivery=on_delivery)
    producer.poll(0)
    time.sleep(0.4)
producer.flush(30)
