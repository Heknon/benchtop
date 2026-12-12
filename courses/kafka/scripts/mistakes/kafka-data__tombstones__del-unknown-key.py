# del cache[key] on a tombstone: crashes with KeyError when the deleted customer is not in the cache
import json
import time

from confluent_kafka import Consumer

import kafkalab

TOPIC = kafkalab.topic("customers")

consumer = Consumer(kafkalab.client_config(group_id=kafkalab.group("cache"), auto_offset_reset="earliest",
                                           enable_auto_commit=False))
consumer.subscribe([TOPIC])

cache = {}
idle_since = time.time()
while time.time() - idle_since < 5:
    msg = consumer.poll(1.0)
    if msg is None or msg.error():
        continue
    idle_since = time.time()
    key = msg.key().decode()
    if msg.value() is None:
        del cache[key]
    else:
        cache[key] = json.loads(msg.value())
consumer.close()

for customer in cache.values():
    kafkalab.sink(customer)
print(f"cache rebuilt: {len(cache)} customers")
