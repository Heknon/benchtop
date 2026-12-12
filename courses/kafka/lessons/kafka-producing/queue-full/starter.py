import json

from confluent_kafka import Producer

import kafkalab

TOPIC = kafkalab.topic("clicks")

# A small local queue, as on a memory-limited container.
producer = Producer(kafkalab.client_config(queue_buffering_max_messages=1000))
waits = 0

for seq in range(20000):
    record = json.dumps({"seq": seq, "page": f"/p/{seq % 50}"})
    try:
        producer.produce(TOPIC, value=record)
    except BufferError:
        # TODO: the queue is full. Skipping the record loses it. Wait for room instead.
        waits += 1
        if waits % 1000 == 1:
            print(f"queue full, skipped seq {seq} ({waits} skipped so far)")
    producer.poll(0)

remaining = producer.flush(30)
print(json.dumps({"produced": 20000, "queue_full_waits": waits, "still_queued": remaining}))
