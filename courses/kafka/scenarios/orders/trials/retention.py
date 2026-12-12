"""kafka-basics/retention: a consumer group is down longer than the topic's retention.

A producer writes steadily to a one-partition topic with short retention. A consumer
group reads for `read_s` seconds and commits, then stays down for `down_s` seconds
while retention deletes old segments. Published while it runs:

- `committed`: the group's committed offset.
- `log_start`: the partition's log start offset.
- `gap`: log start minus committed (0 while the committed offset is still in the log).
  It stops changing when the group resumes, so it ends as the number of records the
  group never saw.
- `resumed_at`: the first offset the group read after it came back.
- `records_skipped`: the same number as the final `gap`, set once the group resumed.
"""

from confluent_kafka import TopicPartition

from . import Trial, trial


@trial("retention")
def retention(t: Trial, rate: float = 10, retention_ms: int = 15000, segment_ms: int = 2000,
              read_s: float = 10, down_s: float = 40, after_s: float = 10) -> None:
    topic = t.topic("events", 1, config={"retention.ms": retention_ms, "segment.ms": segment_ms})
    tp = TopicPartition(topic, 0)
    group = f"trial-retention-{topic[-6:]}"
    producer = t.producer(linger_ms=5)
    state = {"n": 0}

    def produce_for(seconds: float) -> bool:
        steps = max(1, int(seconds * rate))
        for _ in range(steps):
            producer.produce(topic, key=str(state["n"]), value=f"event {state['n']}")
            state["n"] += 1
            producer.poll(0)
            if not t.sleep(1 / rate):
                return False
        producer.flush(10)
        return True

    for m in ("committed", "log_start", "gap", "records_skipped", "resumed_at"):
        t.set(m, 0)

    # 1. The consumer reads for a while and commits, as a healthy service does.
    consumer = t.consumer(group, enable_auto_commit=False)
    consumer.subscribe([topic])
    read = 0
    for _ in range(int(read_s * rate)):
        producer.produce(topic, key=str(state["n"]), value=f"event {state['n']}")
        state["n"] += 1
        producer.poll(0)
        msg = consumer.poll(1 / rate)
        while msg is not None and not msg.error():
            read += 1
            msg = consumer.poll(0)
        if t.stop.is_set():
            consumer.close()
            return
    producer.flush(10)
    msg = consumer.poll(1)
    while msg is not None:
        msg = consumer.poll(0.2)
    consumer.commit(asynchronous=False)
    committed = consumer.committed([tp], timeout=10)[0].offset
    consumer.close()
    t.set("committed", committed)

    # 2. The consumer is down; the producer keeps writing and retention runs.
    watcher = t.consumer()
    for _ in range(int(down_s)):
        if not produce_for(1):
            watcher.close()
            return
        low, _high = watcher.get_watermark_offsets(tp, timeout=10)
        t.set("log_start", low)
        t.set("gap", max(0, low - committed))
    watcher.close()

    # 3. It comes back with auto.offset.reset=earliest, the safer of the two resets.
    low, _high = _watermarks(t, tp)
    consumer = t.consumer(group, enable_auto_commit=False, auto_offset_reset="earliest")
    consumer.subscribe([topic])
    first = None
    for _ in range(int(after_s * 4)):
        msg = consumer.poll(0.25)
        if msg is not None and not msg.error():
            first = msg.offset()
            break
        if t.stop.is_set():
            break
    consumer.close()
    if first is None:
        first = low
    t.set("log_start", low)
    t.set("resumed_at", first)
    t.set("gap", max(0, first - committed))
    t.set("records_skipped", max(0, first - committed))
    t.set("produced", state["n"])


def _watermarks(t: Trial, tp: TopicPartition) -> tuple[int, int]:
    c = t.consumer()
    try:
        return c.get_watermark_offsets(tp, timeout=10)
    finally:
        c.close()
