# zstd with linger 0 and one message per batch: every record is its own batch, so compression gains nothing
import json
import random
import time

from confluent_kafka import Producer

import kafkalab

TOPIC = kafkalab.topic("order-snapshots")
rng = random.Random(7)

producer = Producer(kafkalab.client_config(
    compression_type="zstd",
    linger_ms=0, batch_num_messages=1,
    statistics_interval_ms=1000,
    stats_cb=kafkalab.report_stats,
))

for i in range(5000):
    order = {
        "order_id": f"order-{i}",
        "customer": f"customer-{rng.randint(1, 400)}",
        "status": rng.choice(["created", "paid", "packed", "shipped"]),
        "currency": "EUR",
        "lines": [{"sku": f"sku-{rng.randint(1, 50)}", "qty": rng.randint(1, 3), "price_cents": rng.randint(100, 9000)}
                  for _ in range(3)],
        "shipping_address": {"country": "NL", "city": "Utrecht", "street": "Oudegracht"},
    }
    producer.produce(TOPIC, key=order["order_id"], value=json.dumps(order))
    producer.poll(0)
producer.flush(30)

# Let one more statistics report go out after everything was sent.
end = time.time() + 2.5
while time.time() < end:
    producer.poll(0.5)
print("sent 5000 order snapshots")
