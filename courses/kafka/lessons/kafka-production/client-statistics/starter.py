import json
import time

from confluent_kafka import Producer

import kafkalab

TOPIC = kafkalab.topic("orders")
rtts = []


def on_stats(stats_json: str) -> None:
    # TODO: librdkafka calls this every statistics.interval.ms with a JSON string.
    # Hand it to kafkalab.report_stats, then print one line per report:
    #   stats: queue=<records not yet delivered> rtt_ms=<average broker round trip, ms> sent=<records sent>
    # and keep the round-trip times for the average printed at the end.
    pass


producer = Producer(kafkalab.client_config(statistics_interval_ms=500, stats_cb=on_stats, linger_ms=5))
# The order service's traffic: a burst of 2,000 orders every 0.4 s, for 4 s.
for burst in range(10):
    for j in range(2000):
        i = burst * 2000 + j
        producer.produce(TOPIC, key=f"o-{i}", value=f'{{"order_id": "o-{i}", "amount_cents": {500 + i % 900}}}')
    pause = time.time() + 0.4
    while time.time() < pause:  # poll() returns as soon as it served a callback
        producer.poll(0.05)
producer.flush(30)
end = time.time() + 1.2  # one more report after the last delivery
while time.time() < end:
    producer.poll(0.1)
print(f"average rtt over the run: {sum(rtts) / len(rtts):.2f} ms" if rtts else "average rtt over the run: no samples")
