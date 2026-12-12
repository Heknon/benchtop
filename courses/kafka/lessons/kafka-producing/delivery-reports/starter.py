import json

from confluent_kafka import Producer

import kafkalab

# Where each kind of event goes. The audit team owns `audit-log`; nobody told you
# whether your service may write to it.
ROUTES = {"order": kafkalab.topic("events"), "audit": "audit-log"}

producer = Producer(kafkalab.client_config())
counts = {"delivered": 0, "failed": 0}

for i in range(100):
    kind = "audit" if i % 10 == 9 else "order"
    producer.produce(ROUTES[kind], key=f"e-{i}", value=json.dumps({"seq": i, "kind": kind}))
    # TODO: produce() returned, so this counts the record as delivered. It is not:
    # count what the broker actually answered, record by record.
    counts["delivered"] += 1

remaining = producer.flush(30)
print(json.dumps(counts | {"still_queued": remaining}))
