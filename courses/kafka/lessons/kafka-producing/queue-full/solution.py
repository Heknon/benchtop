import json

from confluent_kafka import Producer

import kafkalab

TOPIC = kafkalab.topic("clicks")

# A small local queue, as on a memory-limited container.
producer = Producer(kafkalab.client_config(queue_buffering_max_messages=1000))
waits = 0

for seq in range(20000):
    record = json.dumps({"seq": seq, "page": f"/p/{seq % 50}"})
    while True:
        try:
            producer.produce(TOPIC, value=record)
            break
        except BufferError:
            # The local queue is full: let the client send and serve delivery reports,
            # which frees room, then try the same record again.
            waits += 1
            producer.poll(0.1)
    producer.poll(0)

remaining = producer.flush(30)
print(json.dumps({"produced": 20000, "queue_full_waits": waits, "still_queued": remaining}))
