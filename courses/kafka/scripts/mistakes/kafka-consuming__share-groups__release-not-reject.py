# RELEASE for records that will never work: they are redelivered instead of rejected
import json
import os
import time

from confluent_kafka import AcknowledgeType, ShareConsumer

import kafkalab

pod = os.environ.get("KAFKALAB_INSTANCE", "1")   # stands in for the pod name
consumer = ShareConsumer(kafkalab.client_config(
    group_id=kafkalab.group("thumbnails"),
    share_acknowledgement_mode="explicit",  # we say, record by record, what happened
    max_poll_records=5,
))
consumer.subscribe([kafkalab.topic("jobs")])


class Unavailable(Exception):
    """The image store did not answer: worth another try."""


def make_thumbnail(job):
    """Simulated work (do not change)."""
    if job["image"].endswith(".tiff"):
        raise ValueError(f"unsupported format: {job['image']}")
    if job["image"].startswith("cold/"):
        raise Unavailable(f"image store timed out for {job['image']}")
    kafkalab.work(100)


last = time.time()
try:
    while time.time() - last < 6:
        for msg in consumer.poll(0.5):
            if msg.error():
                print("error:", msg.error())
                continue
            last = time.time()
            job = json.loads(msg.value())
            try:
                make_thumbnail(job)
                outcome = AcknowledgeType.ACCEPT
            except Unavailable as e:
                outcome = AcknowledgeType.RELEASE   # back to the group: another delivery, maybe another member
                print(f"job {job['id']} delivery {msg.delivery_count()}: {e}")
            except ValueError as e:
                outcome = AcknowledgeType.RELEASE   # will never work: no more deliveries
                print(f"job {job['id']}: {e}")
            consumer.acknowledge(msg, outcome)
            kafkalab.sink({"id": job["id"], "outcome": outcome.name.lower(),
                           "delivery": msg.delivery_count(), "pod": pod})
finally:
    consumer.commit_sync()   # send the last acknowledgements before leaving
    consumer.close()
