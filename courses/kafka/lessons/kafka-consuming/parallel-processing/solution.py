import json
import os
import queue
import threading
import time
import zlib

from confluent_kafka import Consumer, KafkaException, TopicPartition

import kafkalab

TOPIC = kafkalab.topic("events")
ATTEMPT = os.environ.get("KAFKALAB_ATTEMPT", "1")
WORKERS = 8

consumer = Consumer(kafkalab.client_config(
    group_id=kafkalab.group("ledger"),
    auto_offset_reset="earliest",
    enable_auto_commit=False,
    session_timeout_ms=6000,
))

# One queue per worker; a key always goes to the same worker, so its events stay in order.
queues = [queue.Queue() for _ in range(WORKERS)]
done: queue.Queue = queue.Queue()
inflight: dict[int, set[int]] = {}   # partition -> offsets handed out, not finished
highest: dict[int, int] = {}         # partition -> highest offset handed out


def worker(q: queue.Queue) -> None:
    while True:
        msg = q.get()
        event = json.loads(msg.value())
        kafkalab.work(20 + event["id"] * 37 % 60)
        kafkalab.sink({"id": event["id"], "account": event["account"], "seq": event["seq"],
                       "stream": f"{event['account']}/{ATTEMPT}"})
        done.put((msg.partition(), msg.offset()))


for q in queues:
    threading.Thread(target=worker, args=(q,), daemon=True).start()


def commit_finished() -> None:
    """Commit, per partition, up to the first offset that is not finished yet."""
    while True:
        try:
            p, off = done.get_nowait()
        except queue.Empty:
            break
        inflight[p].discard(off)
    offsets = [TopicPartition(TOPIC, p, min(inflight[p]) if inflight[p] else highest[p] + 1) for p in highest]
    if offsets:
        consumer.commit(offsets=offsets, asynchronous=False)


consumer.subscribe([TOPIC])
paused = False
started, last, last_commit = time.time(), None, 0.0
try:
    while True:
        busy = sum(len(s) for s in inflight.values())
        if last and time.time() - last > 5 and busy == 0:
            break
        if time.time() - started > 60:
            break
        # Back-pressure: stop fetching while too much is in flight, but keep calling poll().
        if busy > 200 and not paused:
            consumer.pause(consumer.assignment())
            paused = True
        elif busy < 50 and paused:
            consumer.resume(consumer.assignment())
            paused = False
        msg = consumer.poll(0.1)
        if msg is not None:
            if msg.error():
                raise KafkaException(msg.error())
            last = time.time()
            inflight.setdefault(msg.partition(), set()).add(msg.offset())
            highest[msg.partition()] = max(highest.get(msg.partition(), -1), msg.offset())
            queues[zlib.crc32(msg.key()) % WORKERS].put(msg)
        if time.time() - last_commit > 0.5:
            commit_finished()
            last_commit = time.time()
    commit_finished()
finally:
    consumer.close()
