# max.in.flight=1 instead of idempotence: retries after a timeout still write duplicates
"""Publish 300 payment events to `payments`, one every 20 ms."""

import json
import os
import sys
import time

import kafkalab
from confluent_kafka import Producer

TOPIC = kafkalab.topic("payments")

failed = 0


def on_delivery(err, msg):
    global failed
    if err is not None:
        failed += 1
        print(f"failed seq {json.loads(msg.value())['seq']}: {err.name()}")


# TODO: when a request times out the client sends the batch again, and the broker may
# already have stored the first copy. Make the broker discard those second copies.
producer = Producer(kafkalab.client_config(acks="all", max_in_flight_requests_per_connection=1, request_timeout_ms=int(os.environ["REQUEST_TIMEOUT_MS"]), delivery_timeout_ms=60000))

for seq in range(300):
    producer.produce(TOPIC, key=f"acct-{seq % 7}", value=json.dumps({"seq": seq, "amount": seq * 3 % 97}),
                     on_delivery=on_delivery)
    producer.poll(0)
    time.sleep(0.02)

left = producer.flush(60)
print(json.dumps({"produced": 300, "failed": failed, "still_queued": left}))
sys.exit(1 if failed or left else 0)
