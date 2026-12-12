"""kafka-producing/linger-and-batching: records per request and delivery latency at three
`linger.ms` values, at a steady 1000 records/s to one partition.

Each phase runs `phase_s` seconds with a fresh producer. Published every second for the
current phase:

- `linger_ms`: the phase's linger.ms.
- `records_per_request`: librdkafka's `topics.<t>.batchcnt.avg`, records per batch (one
  partition, so one batch per produce request), over the last statistics window.
- `latency_ms`: the median time from produce() to the delivery report over the last second.

At the end of each phase it also keeps `records_per_request_<linger>` and
`latency_ms_<linger>` (the phase's medians), so they can be compared afterwards.
"""

import json
import statistics
import time

from confluent_kafka import Producer

from . import Trial, trial


@trial("linger-and-batching")
def linger_and_batching(t: Trial, lingers: list | None = None, rate: int = 1000, phase_s: float = 20) -> None:
    lingers = lingers or [0, 20, 100]
    topic = t.topic("batches", 1)
    for m in ("linger_ms", "records_per_request", "latency_ms"):
        t.set(m, 0)
    for linger in lingers:
        lat: list[float] = []
        batch: list[float] = []
        phase_lat: list[float] = []
        phase_batch: list[float] = []

        def on_stats(raw: str) -> None:
            s = json.loads(raw).get("topics", {}).get(topic, {})
            avg = (s.get("batchcnt") or {}).get("avg")
            if avg:
                batch.append(avg)

        # Not t.producer(): it would turn `stats_cb` into `stats.cb`.
        p = Producer(t.conf | {"linger.ms": linger, "batch.num.messages": 10000,
                               "statistics.interval.ms": 1000, "stats_cb": on_stats})
        t.set("linger_ms", linger)
        end = time.time() + phase_s
        next_pub = time.time() + 1
        sent = 0
        start = time.time()
        while time.time() < end:
            due = int((time.time() - start) * rate)
            while sent < due:
                t0 = time.time()
                p.produce(topic, value=b"x" * 100, on_delivery=lambda e, m, t0=t0: lat.append((time.time() - t0) * 1000) if e is None else None)
                sent += 1
            p.poll(0)
            if time.time() >= next_pub:
                next_pub += 1
                if lat:
                    med = statistics.median(lat)
                    t.set("latency_ms", med)
                    phase_lat.append(med)
                    lat.clear()
                if batch:
                    t.set("records_per_request", batch[-1])
                    phase_batch.append(batch[-1])
            if not t.sleep(0.002):
                p.flush(10)
                return
        p.flush(10)
        # Skip the first two seconds of each phase (connection set-up).
        t.set(f"latency_ms_{linger}", statistics.median(phase_lat[2:] or phase_lat or [0]))
        t.set(f"records_per_request_{linger}", statistics.median(phase_batch[2:] or phase_batch or [0]))
