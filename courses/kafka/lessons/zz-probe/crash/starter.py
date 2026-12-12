import json, time
from confluent_kafka import Consumer
import kafkalab

c = Consumer(kafkalab.client_config(group_id=kafkalab.group("workers"), auto_offset_reset="latest"))
c.subscribe([kafkalab.topic("work")])
end = time.time() + 10
while time.time() < end:
    m = c.poll(0.5)
    if m and not m.error():
        kafkalab.sink(json.loads(m.value()))
c.close()
