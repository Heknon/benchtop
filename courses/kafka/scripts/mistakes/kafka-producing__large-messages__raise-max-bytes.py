# raises message.max.bytes on the client: the broker still refuses records over the topic's 1 MB limit
"""Publish 30 scanned documents to `documents`.

Most are a few kilobytes; three are scans of 1.5 to 3 MB. The broker refuses records
over the topic's max.message.bytes (1 MB here).
"""

import base64
import hashlib  # noqa: F401
import json
import random
import sys

import kafkalab
from confluent_kafka import KafkaException, Producer

TOPIC = kafkalab.topic("documents")
INLINE_LIMIT = 900_000  # bytes of value; leaves room for the key, headers and batch overhead


def documents():
    """30 documents: (id, body). Bodies are random bytes, so they do not compress."""
    for i in range(30):
        rng = random.Random(i)
        size = rng.randint(1_500_000, 3_000_000) if i in (5, 13, 22) else rng.randint(2_000, 20_000)
        yield f"doc-{i}", rng.randbytes(size)


failed = []


def on_delivery(err, msg):
    if err is not None:
        failed.append((msg.key().decode(), err.name()))


producer = Producer(kafkalab.client_config(acks="all", message_max_bytes=5_000_000))

for seq, (doc_id, body) in enumerate(documents()):
    # TODO: a value over INLINE_LIMIT cannot go on the topic. Store the body aside with
    # kafkalab.sink(...) and produce a small reference to it instead (a claim check).
    event = {"seq": seq, "id": doc_id, "size": len(body),
             "body": base64.b64encode(body).decode()}
    try:
        producer.produce(TOPIC, key=doc_id, value=json.dumps(event), on_delivery=on_delivery)
    except KafkaException as e:  # refused before it was queued (librdkafka checks message.max.bytes)
        failed.append((doc_id, e.args[0].name()))
    producer.poll(0)

producer.flush(30)
for doc_id, reason in failed:
    print(f"failed {doc_id}: {reason}")
print(json.dumps({"published": 30 - len(failed), "failed": len(failed)}))
sys.exit(1 if failed else 0)
