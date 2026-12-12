# prints rtt avg as given (microseconds) and calls it milliseconds
import json
import time

from confluent_kafka import Producer

import kafkalab

TOPIC = kafkalab.topic("orders")
rtts = []


def on_stats(stats_json: str) -> None:
    kafkalab.report_stats(stats_json)  # the lab keeps a copy to check against
    s = json.loads(stats_json)
    # Real brokers only (bootstrap entries have nodeid -1), and only those with samples.
    # rtt is in microseconds.
    live = [b["rtt"]["avg"] for b in s["brokers"].values() if b["nodeid"] >= 0 and b["rtt"]["cnt"] > 0]
    rtt_ms = sum(live) / len(live) if live else 0.0
    if live:
        rtts.append(rtt_ms)
    print(f"stats: queue={s['msg_cnt']} rtt_ms={rtt_ms:.2f} sent={s['txmsgs']}")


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
print(f"average rtt over the run: {sum(rtts) / len(rtts):.2f} ms")
