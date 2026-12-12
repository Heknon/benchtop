import json
import time

from confluent_kafka import Consumer, KafkaException

import kafkalab

consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("renderers"),
    auto_offset_reset="earliest",
    enable_auto_commit=False,
    max_poll_interval_ms=6000,   # the platform team's setting: a stuck member is replaced within 6 s
    session_timeout_ms=6000,     # librdkafka requires max.poll.interval.ms >= session.timeout.ms
))
consumer.subscribe([kafkalab.topic("jobs")])

started, last = time.time(), None
try:
    while time.time() - (last or started) < (8 if last else 30) and time.time() - started < 50:
        # One job per call: about 1.5 s between two calls, well inside the 6 s limit.
        batch = consumer.consume(1, timeout=1.0)
        if not batch:
            continue
        last = time.time()
        for msg in batch:
            if msg.error():
                print("consumer error:", msg.error().name())
                continue
            job = json.loads(msg.value())
            kafkalab.work(1500)  # render the invoice PDF
            kafkalab.sink({"job_id": job["job_id"]})
        last = time.time()
        try:
            consumer.commit(asynchronous=False)
        except KafkaException as e:
            print("commit failed:", e.args[0].name())
finally:
    consumer.close()
