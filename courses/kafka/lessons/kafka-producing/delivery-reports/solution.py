import json

from confluent_kafka import Producer

import kafkalab

# Where each kind of event goes. The audit team owns `audit-log`; nobody told you
# whether your service may write to it.
ROUTES = {"order": kafkalab.topic("events"), "audit": "audit-log"}

producer = Producer(kafkalab.client_config())
counts = {"delivered": 0, "failed": 0}


def on_delivery(err, msg):
    """Called once per record, from poll() or flush(), when the broker answered or the client gave up."""
    if err is not None:
        counts["failed"] += 1
        print(f"failed to {msg.topic()}: {err.name()}")
    else:
        counts["delivered"] += 1


for i in range(100):
    kind = "audit" if i % 10 == 9 else "order"
    producer.produce(ROUTES[kind], key=f"e-{i}", value=json.dumps({"seq": i, "kind": kind}), on_delivery=on_delivery)
    producer.poll(0)  # serve the reports of records that have finished

remaining = producer.flush(30)
print(json.dumps(counts | {"still_queued": remaining}))
