"""kafka-producing/retries-that-reorder: per-key order under retriable errors, with several
requests in flight, without and then with idempotence.

Kafka 4.x caps the effective min.insync.replicas at the replica count
(Partition.effectiveMinIsr), so raising it above 3 fails nothing, and a replication
throttle never applies to an in-sync replica, so it cannot shrink the ISR either. Instead
the trial kills one follower of its own one-partition topic (and starts it again before it
returns), so the ISR is 2. Then, while a producer writes numbered records for
`keys` keys, it flips the topic's min.insync.replicas to 3 for `fault_ms` every `every_s`
seconds. Batches that arrive during a flip fail with the retriable NOT_ENOUGH_REPLICAS;
batches sent just after it succeed, and the failed ones are retried behind them.

Published:

- `inversions`: records of the phase just read back whose `seq` is lower than one already
  stored for the same key (0 until the first phase has been read back).
- `inversions_plain`, `inversions_idempotent`, and per phase `duplicates_`, `records_`,
  `failed_` (delivery reports with an error), `retried_` (librdkafka's `txretries`).
- `phase`: 1 while the plain producer runs, 2 for the idempotent one; `isr`: ISR size
  when the phases started.
"""

import json
import time

from confluent_kafka import Producer, TopicCollection
from confluent_kafka.admin import AlterConfigOpType, ConfigEntry, ConfigResource

from . import VALUES, Trial, trial


def _retry(fn, tries: int = 3):
    """Admin calls can time out while a broker is down; try again a couple of times."""
    for i in range(tries):
        try:
            return fn()
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(1)


def _topic_set(t: Trial, topic: str, key: str, value: str) -> None:
    res = ConfigResource("TOPIC", topic, incremental_configs=[
        ConfigEntry(key, value, incremental_operation=AlterConfigOpType.SET)])
    _retry(lambda: [f.result(10) for f in t.admin.incremental_alter_configs([res]).values()])


def _partition(t: Trial, topic: str):
    return _retry(lambda: t.admin.describe_topics(TopicCollection([topic]))[topic].result(10).partitions[0])


def _read_back(t: Trial, topic: str, phase: int, expect: int) -> tuple[int, int, int]:
    c = t.consumer(enable_auto_commit=False)
    c.subscribe([topic])
    last: dict[str, int] = {}
    seen: set[tuple[str, int]] = set()
    inversions = dups = n = 0
    idle = time.time()
    try:
        while n < expect and time.time() - idle < 15:
            m = c.poll(1)
            if m is None or m.error():
                continue
            idle = time.time()
            v = json.loads(m.value())
            if v.get("phase") != phase:
                continue
            n += 1
            k, s = v["key"], v["seq"]
            if (k, s) in seen:
                dups += 1
                continue
            seen.add((k, s))
            if s < last.get(k, -1):
                inversions += 1
            last[k] = max(s, last.get(k, -1))
    finally:
        c.close()
    return inversions, dups, n


@trial("retries-that-reorder")
def retries_that_reorder(t: Trial, **kw) -> None:
    try:
        _run(t, **kw)
    except Exception as e:  # keep the reason: some client exceptions have an empty str()
        import traceback
        mine = [f"{f.name}:{f.lineno}" for f in traceback.extract_tb(e.__traceback__) if f.filename.endswith("retries_that_reorder.py")]
        raise RuntimeError(f"{e!r} at {' > '.join(mine)}") from e


def _run(t: Trial, rate: int = 2000, keys: int = 10, phase_s: float = 15,
                         every_s: float = 0.5, fault_ms: int = 150, in_flight: int = 5,
                         shrink_s: float = 30) -> None:
    for m in ("inversions", "phase", "isr"):
        t.set(m, 0)
    topic = t.topic("reorder", 1, config={"min.insync.replicas": "2"})
    part = _partition(t, topic)
    follower = next(r.id for r in part.replicas if r.id != part.leader.id)
    t.set("debug_follower", follower)
    t.broker("kill", follower)
    t.set("debug_step", 1)
    try:
        # The controller fences the broker after broker.session.timeout.ms and shrinks the ISR.
        start = time.time()
        while time.time() - start < shrink_s:
            try:
                isr = len(_partition(t, topic).isr)
                t.set("debug_isr_seen", isr)
                if isr <= 2:
                    break
            except Exception as e:
                t.set("debug_describe_errors", VALUES.get((t.name, "debug_describe_errors"), 0) + 1)
                t.error = repr(e)[:200]
            if not t.sleep(0.5):
                return
        t.set("debug_step", 2)
        t.set("isr", len(_partition(t, topic).isr))
        for phase, (label, idem) in enumerate((("plain", False), ("idempotent", True)), start=1):
            if not _phase(t, topic, phase, label, idem, rate, keys, phase_s, every_s, fault_ms, in_flight):
                return
    finally:
        try:
            _topic_set(t, topic, "min.insync.replicas", "2")
        finally:
            t.broker("start", follower)


def _phase(t, topic, phase, label, idem, rate, keys, phase_s, every_s, fault_ms, in_flight) -> bool:
    failed = [0]
    retries = [0]

    def on_delivery(err, msg):
        if err is not None:
            failed[0] += 1

    def on_stats(raw: str) -> None:
        retries[0] = sum(b.get("txretries", 0) for b in json.loads(raw).get("brokers", {}).values())

    # Not t.producer(): it would turn `stats_cb` into `stats.cb`.
    p = Producer(t.conf | {"enable.idempotence": idem, "acks": "all", "linger.ms": 5,
                           "max.in.flight.requests.per.connection": in_flight,
                           "retry.backoff.ms": 100, "delivery.timeout.ms": 60000,
                           "statistics.interval.ms": 1000, "stats_cb": on_stats})
    t.set("phase", phase)
    start = time.time()
    next_fault = start + every_s
    sent = 0
    ok = True
    try:
        while time.time() - start < phase_s:
            due = int((time.time() - start) * rate)
            while sent < due:
                key = f"k{sent % keys}"
                p.produce(topic, key=key, value=json.dumps({"phase": phase, "key": key, "seq": sent}),
                          on_delivery=on_delivery)
                sent += 1
            p.poll(0)
            if time.time() >= next_fault:
                next_fault += every_s
                _topic_set(t, topic, "min.insync.replicas", "3")
                p.poll(fault_ms / 1000)
                _topic_set(t, topic, "min.insync.replicas", "2")
            if not t.sleep(0.002):
                ok = False
                break
    finally:
        _topic_set(t, topic, "min.insync.replicas", "2")
        p.flush(60)
        p.poll(1.5)  # one more statistics callback
    if not ok:
        return False
    inv, dups, n = _read_back(t, topic, phase, sent)
    t.set(f"inversions_{label}", inv)
    t.set(f"duplicates_{label}", dups)
    t.set(f"records_{label}", n)
    t.set(f"failed_{label}", failed[0])
    t.set(f"retried_{label}", retries[0])
    t.set("inversions", inv)
    return True
