"""kafka-production/measuring-clients: end-to-end latency (produce() to the consumer's
poll() returning the record) under three consumer fetch settings, at a steady low rate.

A producer thread writes `rate` small records/s (each carries its send time) to a
3-partition topic for the whole trial. A consumer, a fresh group per phase, reads them for
`phase_s` seconds with, in turn:

1. `default`: fetch.min.bytes=1, fetch.wait.max.ms=500 (librdkafka's defaults).
2. `min_bytes`: fetch.min.bytes=`min_bytes`, fetch.wait.max.ms=500.
3. `min_bytes_short_wait`: fetch.min.bytes=`min_bytes`, fetch.wait.max.ms=`short_wait_ms`.

Published every second: `phase` (1, 2, 3) and `e2e_p99_ms` (the steady-state metric) and
`e2e_p50_ms`, percentiles over the last 5 s of the current phase, skipping the phase's
first 3 s. At the end of each phase: `p50_ms_<phase>` and `p99_ms_<phase>` over the whole
phase (after its first 3 s), and `records_per_s`, the rate the consumer read.
"""

from __future__ import annotations

import threading
import time

from . import Trial, trial


def _pct(xs: list[float], q: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    return s[min(len(s) - 1, int(q * len(s)))]


@trial("measuring-clients")
def measuring_clients(t: Trial, rate: int = 200, phase_s: float = 30, min_bytes: int = 100000, short_wait_ms: int = 50) -> None:
    topic = t.topic("e2e", 3)
    done = threading.Event()

    def produce() -> None:
        p = t.producer(linger_ms=0)
        start, sent = time.time(), 0
        while not done.is_set():
            due = int((time.time() - start) * rate)
            while sent < due:
                p.produce(topic, key=str(sent % 64), value=repr(time.time()).encode())
                sent += 1
            p.poll(0.005)
        p.flush(5)

    prod = threading.Thread(target=produce, daemon=True, name="trial-measuring-clients-producer")
    prod.start()
    phases = [
        ("default", {"fetch.min.bytes": 1, "fetch.wait.max.ms": 500}),
        ("min_bytes", {"fetch.min.bytes": min_bytes, "fetch.wait.max.ms": 500}),
        ("min_bytes_short_wait", {"fetch.min.bytes": min_bytes, "fetch.wait.max.ms": short_wait_ms}),
    ]
    try:
        for n, (name, conf) in enumerate(phases, 1):
            c = t.consumer(None, auto_offset_reset="latest", **{k.replace(".", "_"): v for k, v in conf.items()})
            c.subscribe([topic])
            t.set("phase", n)
            start = time.time()
            window: list[tuple[float, float]] = []  # (arrival, latency ms)
            whole: list[float] = []
            next_pub = start + 1
            try:
                while time.time() - start < phase_s:
                    if t.stop.is_set():
                        return
                    # poll() returns as soon as a record is there; consume(n, timeout) would
                    # wait for n records or the timeout and add its own latency.
                    for m in filter(None, [c.poll(0.05)]):
                        if m.error():
                            continue
                        now = time.time()
                        if now - start < 3:  # assignment and the first fetches
                            continue
                        lat = (now - float(m.value())) * 1000
                        window.append((now, lat))
                        whole.append(lat)
                    if time.time() >= next_pub:
                        next_pub += 1
                        cut = time.time() - 5
                        window = [w for w in window if w[0] >= cut]
                        lats = [w[1] for w in window]
                        if lats:
                            t.set("e2e_p50_ms", _pct(lats, 0.5))
                            t.set("e2e_p99_ms", _pct(lats, 0.99))
            finally:
                c.close()
            t.set(f"p50_ms_{name}", _pct(whole, 0.5))
            t.set(f"p99_ms_{name}", _pct(whole, 0.99))
            t.set("records_per_s", len(whole) / max(1.0, phase_s - 3))
    finally:
        done.set()
        prod.join(10)
