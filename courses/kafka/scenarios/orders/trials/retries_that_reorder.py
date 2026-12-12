"""kafka-producing/retries-that-reorder: per-key order when requests time out and are
retried with several in flight, without and then with idempotence.

One partition (RF 3), `keys` keys, `rate` records/s, `in_flight` requests in flight, and a
`request_timeout_ms` short enough that some requests time out while the broker is still
storing them. The client sends those batches again; meanwhile later batches have been
stored. Each phase lasts `phase_s` and is then read back in offset order.

(Two other faults were tried and do nothing on Kafka 4.3: min.insync.replicas above the
replica count, which Partition.effectiveMinIsr caps at the replica count, and a
replication throttle, which never applies to in-sync replicas. A killed follower makes the
lab's admin calls time out, so the fault cannot be toggled.)

Published:

- `inversions`: in the phase just read back, records whose `seq` is lower than one already
  read for the same key: what a consumer sees as a key going backwards (0 until the first
  phase has been read back).
- `inversions_plain`, `inversions_idempotent`; per phase `duplicates_` (copies of a
  (key, seq) already read), `late_firsts_` (inversions that are a record's first copy, so not
  just a repeat), `records_`, `failed_` (delivery reports with an error).
- `phase`: 1 while the plain producer runs, 2 for the idempotent one.
"""

import json
import time

from confluent_kafka import Producer

from . import Trial, trial


def _read_back(t: Trial, topic: str, phase: int, expect: int) -> tuple[int, int, int, int]:
    c = t.consumer(enable_auto_commit=False)
    c.subscribe([topic])
    top: dict[str, int] = {}
    seen: set[tuple[str, int]] = set()
    inversions = dups = n = late = 0
    idle = time.time()
    try:
        while time.time() - idle < 10:
            m = c.poll(1)
            if m is None or m.error():
                continue
            idle = time.time()
            v = json.loads(m.value())
            if v.get("phase") != phase:
                continue
            n += 1
            k, s = v["key"], v["seq"]
            first = (k, s) not in seen
            dups += not first
            seen.add((k, s))
            if s < top.get(k, -1):
                inversions += 1
                late += first
            top[k] = max(s, top.get(k, -1))
            if n >= expect and len(seen) >= expect:
                break
    finally:
        c.close()
    return inversions, dups, n, late


@trial("retries-that-reorder")
def retries_that_reorder(t: Trial, rate: int = 1000, keys: int = 10, phase_s: float = 15,
                         in_flight: int = 5, request_timeout_ms: int = 10) -> None:
    for m in ("inversions", "phase"):
        t.set(m, 0)
    topic = t.topic("reorder", 1)
    for phase, (label, idem) in enumerate((("plain", False), ("idempotent", True)), start=1):
        failed = [0]

        def on_delivery(err, msg, failed=failed):
            if err is not None:
                failed[0] += 1

        p = Producer(t.conf | {"enable.idempotence": idem, "acks": "all", "linger.ms": 5,
                               "max.in.flight.requests.per.connection": in_flight,
                               "request.timeout.ms": request_timeout_ms, "delivery.timeout.ms": 60000})
        t.set("phase", phase)
        start = time.time()
        sent = 0
        while time.time() - start < phase_s:
            due = int((time.time() - start) * rate)
            while sent < due:
                key = f"k{sent % keys}"
                p.produce(topic, key=key, value=json.dumps({"phase": phase, "key": key, "seq": sent}),
                          on_delivery=on_delivery)
                sent += 1
            p.poll(0)
            if not t.sleep(0.002):
                p.flush(10)
                return
        p.flush(60)
        inv, dups, n, late = _read_back(t, topic, phase, sent)
        t.set(f"late_firsts_{label}", late)
        t.set(f"inversions_{label}", inv)
        t.set(f"duplicates_{label}", dups)
        t.set(f"records_{label}", n)
        t.set(f"failed_{label}", failed[0])
        t.set("inversions", inv)
