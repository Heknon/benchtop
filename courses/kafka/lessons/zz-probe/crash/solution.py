import json, time
from confluent_kafka import Consumer
import kafkalab

c = Consumer(kafkalab.client_config(group_id=kafkalab.group("workers"), auto_offset_reset="earliest", enable_auto_commit=False, session_timeout_ms=6000, heartbeat_interval_ms=1000))
c.subscribe([kafkalab.topic("work")])
idle = time.time()
while time.time() - idle < 12:
    m = c.poll(0.5)
    if m is None or m.error():
        continue
    idle = time.time()
    kafkalab.sink(json.loads(m.value()))
    time.sleep(0.02)
    c.commit(m, asynchronous=False)
c.close()
