"""kafka-producing/retries-that-reorder: per-key order under retriable errors, with several
requests in flight, without and then with idempotence.

Kafka 4.x caps the effective min.insync.replicas at the replica count
(Partition.effectiveMinIsr), so raising it above 3 fails nothing. Instead the trial makes
one follower of its own one-partition topic fall out of the ISR (a replication throttle on
that replica only), so the ISR is 2. Then, while a producer writes numbered records for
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

from . import Trial, trial

THROTTLE = "follower.replication.throttled.rate"


def _topic_set(t: Trial, topic: str, key: str, value: str) -> None:
    res = ConfigResource("TOPIC", topic, incremental_configs=[
        ConfigEntry(key, value, incremental_operation=AlterConfigOpType.SET)])
    for f in t.admin.incremental_alter_configs([res]).values():
        f.result(10)


def _broker_throttle(t: Trial, broker: int, bps: int) -> None:
    op = AlterConfigOpType.SET if bps else AlterConfigOpType.DELETE
    res = ConfigResource(ConfigResource.Type.BROKER, str(broker), incremental_configs=[
        ConfigEntry(THROTTLE, str(bps) if bps else None, incremental_operation=op)])
    for f in t.admin.incremental_alter_configs([res]).values():
        try:
            f.result(15)
        except Exception:  # the change usually applies even when the future times out
            pass


def _partition(t: Trial, topic: str):
    d = t.admin.describe_topics(TopicCollection([topic]))[topic].result(10)
    return d.partitions[0]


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
def retries_that_reorder(t: Trial, rate: int = 2000, keys: int = 10, phase_s: float = 15,
                         every_s: float = 0.5, fault_ms: int = 150, in_flight: int = 5,
                         throttle_bps: int = 20000, shrink_s: float = 40) -> None:
    for m in ("inversions", "phase", "isr"):
        t.set(m, 0)
    topic = t.topic("reorder", 1, config={"min.insync.replicas": "2"})
    part = _partition(t, topic)
    follower = next(r.id for r in part.replicas if r.id != part.leader.id)
    _topic_set(t, topic, "follower.replication.throttled.replicas", f"0:{follower}")
    _broker_throttle(t, follower, throttle_bps)
    try:  # DEBUG
        for f in t.admin.describe_configs([ConfigResource(ConfigResource.Type.BROKER, str(follower))]).values():
            t.set("debug_rate", float(f.result(15)[THROTTLE].value or -1))
        for f in t.admin.describe_configs([ConfigResource("TOPIC", topic)]).values():
            t.set("debug_replicas_set", 1.0 if f.result(15)["follower.replication.throttled.replicas"].value else 0.0)
    except Exception as e:
        t.set("debug_err", 1)
        t.error = str(e)[:200]
    try:
        # Write filler until the throttled follower drops out of the ISR.
        filler = t.producer(acks="1", linger_ms=20)
        start = time.time()
        while time.time() - start < shrink_s:
            for _ in range(rate // 10):
                filler.produce(topic, value=json.dumps({"phase": 0, "pad": "x" * 200}))
            filler.poll(0)
            if len(_partition(t, topic).isr) < 3:
                break
            if not t.sleep(0.1):
                return
        filler.flush(30)
        t.set("isr", len(_partition(t, topic).isr))
        for phase, (label, idem) in enumerate((("plain", False), ("idempotent", True)), start=1):
            if not _phase(t, topic, phase, label, idem, rate, keys, phase_s, every_s, fault_ms, in_flight):
                return
    finally:
        _topic_set(t, topic, "min.insync.replicas", "2")
        _broker_throttle(t, follower, 0)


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
