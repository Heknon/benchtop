"""kafka-streams/record-cache: how many output records a Kafka Streams count emits for N
input records, with the default record cache and with the cache turned off.

The trial writes `inputs` records over `keys` keys to a topic, then runs
`java/RecordCacheTrial.java` (a count per key) twice on its own application id: first
with `statestore.cache.max.bytes` at its default (10 MiB), then with 0. Each run lasts
`run_s` seconds with `commit.interval.ms` at its default (30 s) and ends with close().
After each run it counts the records on the output topic and publishes
`outputs_per_100_inputs` (the steady-state metric), plus `outputs_cache_default`,
`outputs_cache_off` and `inputs`. Phase two starts `phase2_at_s` after the trial starts,
so each value holds for a predictable window.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from confluent_kafka import TopicPartition

from . import Trial, trial

JAVA = Path(__file__).resolve().parent.parent / "java" / "RecordCacheTrial.java"
LOG = "/tmp/orders-trial-record-cache.log"


def _count(t: Trial, topic: str) -> int:
    """Records on the topic (high minus low watermark), retried through broker hiccups."""
    for attempt in range(6):
        c = t.consumer(enable_auto_commit=False)
        try:
            meta = c.list_topics(timeout=10).topics[topic]  # full metadata: a named request can auto-create
            return sum(hi - lo for lo, hi in (c.get_watermark_offsets(TopicPartition(topic, p), timeout=10) for p in meta.partitions))
        except Exception:
            if attempt == 5:
                raise
            time.sleep(2)
        finally:
            c.close()
    return 0


def _run(t: Trial, src: str, dst: str, app_id: str, cache: int, run_s: int) -> bool:
    """Run the Java count; False if the trial was stopped meanwhile."""
    home = os.environ.get("KAFKA_HOME", "/opt/kafka")
    state = tempfile.mkdtemp(prefix="trial-record-cache-")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": "/tmp", "JAVA_TOOL_OPTIONS": "-XX:+UseSerialGC -Xmx256m",
           "KAFKA_BOOTSTRAP": t.conf["bootstrap.servers"], "KAFKA_USERNAME": t.conf["sasl.username"], "KAFKA_PASSWORD": t.conf["sasl.password"]}
    if os.environ.get("JAVA_HOME"):
        env["JAVA_HOME"] = os.environ["JAVA_HOME"]
    log = open("/tmp/orders-trial-record-cache.log", "ab")
    proc = subprocess.Popen(["java", f"-Dlog4j2.configurationFile={home}/config/tools-log4j2.yaml", "-cp", f"{home}/libs/*", str(JAVA),
                             src, dst, app_id, str(cache), str(run_s), state], env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        while proc.poll() is None:
            if not t.sleep(0.5):
                proc.kill()
                return False
        return True
    finally:
        if proc.poll() is None:
            proc.kill()
        shutil.rmtree(state, ignore_errors=True)


def _drop_internal(t: Trial, app_id: str) -> None:
    try:
        names = [n for n in t.admin.list_topics(timeout=10).topics if n.startswith(app_id + "-")]
        if names:
            for f in t.admin.delete_topics(names).values():
                f.result(30)
        t.admin.delete_consumer_groups([app_id])[app_id].result(30)
    except Exception as e:  # leave a trace; the platform's cleanup still deletes t.topics
        with open(LOG, "a") as log:
            log.write(f"cleanup of {app_id}: {e!r}\n")


@trial("record-cache")
def record_cache(t: Trial, inputs: int = 2000, keys: int = 50, run_s: int = 20, phase2_at_s: float = 60) -> None:
    start = time.monotonic()
    src = t.topic("in", 3)
    p = t.producer(linger_ms=20)
    for i in range(inputs):
        p.produce(src, key=f"customer-{i % keys}", value=f"order-{i}")
    p.flush(30)
    t.set("inputs", inputs)
    for phase, cache in (("default", 10 * 1024 * 1024), ("off", 0)):
        if phase == "off":
            wait = phase2_at_s - (time.monotonic() - start)
            if wait > 0 and not t.sleep(wait):
                return
        dst = t.topic(f"out-{phase}", 3)
        app_id = f"trial-record-cache-{phase}-{uuid.uuid4().hex[:6]}"
        try:
            if not _run(t, src, dst, app_id, cache, run_s):
                return
            time.sleep(1)
            out = _count(t, dst)
        finally:
            _drop_internal(t, app_id)
        t.set(f"outputs_cache_{phase}", out)
        t.set("outputs_per_100_inputs", 100 * out / inputs)
