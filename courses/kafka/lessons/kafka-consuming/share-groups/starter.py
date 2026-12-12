import json
import os
import time

from confluent_kafka import ShareConsumer

import kafkalab

pod = os.environ.get("KAFKALAB_INSTANCE", "1")   # stands in for the pod name
consumer = ShareConsumer(kafkalab.client_config(
    group_id=kafkalab.group("thumbnails"),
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
                outcome = "accept"
            except (Unavailable, ValueError) as e:
                # TODO: in the default (implicit) mode the next poll accepts every record it
                # handed out, failed or not. Say per record what should happen to it.
                outcome = "failed"
                print(f"job {job['id']}: {e}")
            kafkalab.sink({"id": job["id"], "outcome": outcome,
                           "delivery": msg.delivery_count(), "pod": pod})
finally:
    consumer.close()
