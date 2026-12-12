"""kafka-production/throttled: what a producer over its byte-rate quota sees.

A producer with its own client id (`trial-throttled-<hex>`) offers `rate` records/s of
`size` bytes to a 3-partition topic for `total_s` seconds. From `quota_at_s` to
`quota_until_s` the trial puts a `producer_byte_rate` quota of `quota_bytes` on that
client id with `kafka-configs.sh` (as admin), and removes it afterwards, also when the
trial is stopped or fails.

Published every second:

- `delivered_kb_per_s`: KB acknowledged per second over the last 10 s (the steady-state
  metric; quota enforcement is bursty, so shorter windows swing between 0 and full rate).
- `throttle_ms`: the largest `brokers.*.throttle.avg` per statistics window (librdkafka
  reports the throttle time brokers asked for, in ms), averaged over the last 10 windows.
- `queued`: records produced but not yet acknowledged (`len(producer)`).
- `errors`: delivery reports with an error so far.
- `quota_on`: 1 while the quota is set.

Records still queued at the end are purged and not counted as errors.
"""

from __future__ import annotations

import json
import threading
import os
import subprocess
import tempfile
import time
import uuid

from confluent_kafka import Producer

from . import Trial, trial


def _quota(t: Trial, client_id: str, rate: int | None) -> None:
    home = os.environ.get("KAFKA_HOME", "/opt/kafka")
    with tempfile.NamedTemporaryFile("w", prefix="trial-throttled-", suffix=".properties", delete=False) as f:
        f.write("security.protocol=SASL_PLAINTEXT\nsasl.mechanism=SCRAM-SHA-512\n"
                "sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required "
                f'username="{t.conf["sasl.username"]}" password="{t.conf["sasl.password"]}";\n')
    change = ["--add-config", f"producer_byte_rate={rate}"] if rate else ["--delete-config", "producer_byte_rate"]
    env = dict(os.environ, KAFKA_HEAP_OPTS="-Xmx128m")
    try:
        r = None
        for _ in range(3):
            r = subprocess.run([f"{home}/bin/kafka-configs.sh", "--bootstrap-server", t.conf["bootstrap.servers"], "--command-config", f.name,
                                "--entity-type", "clients", "--entity-name", client_id, "--alter", *change],
                               capture_output=True, text=True, timeout=60, env=env)
            if r.returncode == 0:
                return
            time.sleep(2)
        raise RuntimeError(f"kafka-configs failed: {r.stderr.strip()[-200:] if r else ''}")
    finally:
        os.unlink(f.name)


@trial("throttled")
def throttled(t: Trial, rate: int = 1000, size: int = 1000, quota_bytes: int = 200_000,
              quota_at_s: float = 20, quota_until_s: float = 60, total_s: float = 80) -> None:
    topic = t.topic("bulk", 3)
    client_id = f"trial-throttled-{uuid.uuid4().hex[:6]}"
    acked: list[tuple[float, int]] = []
    state = {"errors": 0, "throttle": 0.0}

    def on_delivery(err, msg) -> None:
        if err is None:
            acked.append((time.time(), len(msg.value())))
        elif err.code() != -152:  # _PURGE_QUEUE: our own clean-up at the end
            state["errors"] += 1

    def on_stats(raw: str) -> None:
        s = json.loads(raw)
        vals = [b.get("throttle", {}).get("avg", 0) for b in s.get("brokers", {}).values() if b.get("nodeid", -1) >= 0]
        state["throttle"] = max(vals) if vals else 0.0

    # Not t.producer(): it would turn `stats_cb` into `stats.cb`.
    p = Producer(t.conf | {"client.id": client_id, "linger.ms": 10, "statistics.interval.ms": 1000, "stats_cb": on_stats})
    payload = b"x" * size
    for m in ("delivered_kb_per_s", "throttle_ms", "queued", "errors", "quota_on"):
        t.set(m, 0)
    quota_on = False
    throttles: list[float] = []
    start = time.time()
    sent = 0
    next_pub = start + 1
    try:
        while time.time() - start < total_s:
            if t.stop.is_set():
                return
            el = time.time() - start
            # kafka-configs.sh is a JVM that takes a few seconds: run it beside the loop.
            if not quota_on and quota_at_s <= el < quota_until_s:
                quota_on = True
                threading.Thread(target=_quota, args=(t, client_id, quota_bytes), daemon=True).start()
            elif quota_on and el >= quota_until_s:
                quota_on = False
                threading.Thread(target=_quota, args=(t, client_id, None), daemon=True).start()
            due = int(el * rate)
            while sent < due:
                try:
                    p.produce(topic, key=str(sent % 100), value=payload, on_delivery=on_delivery)
                    sent += 1
                except BufferError:
                    break
            p.poll(0.02)
            if time.time() >= next_pub:
                next_pub += 1
                cut = time.time() - 10
                acked[:] = [a for a in acked if a[0] >= cut]
                t.set("delivered_kb_per_s", sum(a[1] for a in acked) / min(10.0, time.time() - start) / 1000)
                throttles.append(state["throttle"])
                t.set("throttle_ms", sum(throttles[-10:]) / len(throttles[-10:]))
                t.set("queued", len(p))
                t.set("errors", state["errors"])
                t.set("quota_on", 1 if quota_on else 0)
    finally:
        time.sleep(3)  # a set or delete still running in its thread
        try:
            _quota(t, client_id, None)  # always, in case a removal above did not run
        except RuntimeError:
            pass  # nothing left to remove
        p.purge()
        p.flush(5)
