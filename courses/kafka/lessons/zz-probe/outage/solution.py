import json
import time
from confluent_kafka import Producer
import kafkalab
p = Producer(kafkalab.client_config(acks="all", delivery_timeout_ms=45000))
for i in range(30):
    p.produce(kafkalab.topic("events"), value=json.dumps({"seq": i, "pad": "x" * 200}), on_delivery=lambda e, m: print("failed", e) if e else None)
    p.poll(0)
    time.sleep(0.4)
p.flush(45)
