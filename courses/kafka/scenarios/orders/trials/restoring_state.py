"""kafka-streams/restoring-state: how long a Streams app takes to write its first output
after the instance that owned a stateful task leaves, without and with a standby replica.

The trial writes `records` records with distinct keys to a one-partition topic, then runs
`java/RestoreTrial.java` twice on fresh application ids: first with
`num.standby.replicas = 0`, then with 1. Each run starts instance A, lets it count every
record into a store (so the store's changelog holds `records` entries), starts instance B,
waits for B's standby to catch up when there is one, closes A with a leave-group, and
measures the time until B writes its first output. Published: `seconds_to_first_output`
(the steady-state metric; it holds the latest run's value), `first_output_s_no_standby`,
`first_output_s_standby`, `restored_no_standby` and `restored_standby` (records B read
from the changelog before taking over), and `records`. The second run starts
`phase2_at_s` after the trial starts, so each value holds for a predictable window.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from . import Trial, trial

JAVA = Path(__file__).resolve().parent.parent / "java" / "RestoreTrial.java"
LOG = "/tmp/orders-trial-restoring-state.log"


def _run(t: Trial, src: str, dst: str, app_id: str, standbys: int, records: int) -> str | None:
    """Run the Java program; its output, or None if the trial was stopped meanwhile."""
    home = os.environ.get("KAFKA_HOME", "/opt/kafka")
    state = tempfile.mkdtemp(prefix="trial-restoring-state-")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": "/tmp", "JAVA_TOOL_OPTIONS": "-XX:+UseSerialGC -Xmx384m",
           "KAFKA_BOOTSTRAP": t.conf["bootstrap.servers"], "KAFKA_USERNAME": t.conf["sasl.username"], "KAFKA_PASSWORD": t.conf["sasl.password"]}
    if os.environ.get("JAVA_HOME"):
        env["JAVA_HOME"] = os.environ["JAVA_HOME"]
    out = tempfile.NamedTemporaryFile(prefix="trial-restoring-state-", suffix=".out", delete=False)
    proc = subprocess.Popen(["java", f"-Dlog4j2.configurationFile={home}/config/tools-log4j2.yaml", "-cp", f"{home}/libs/*", str(JAVA),
                             src, dst, app_id, str(standbys), state, str(records)], env=env, stdout=out, stderr=subprocess.STDOUT)
    try:
        while proc.poll() is None:
            if not t.sleep(0.5):
                proc.kill()
                return None
        text = Path(out.name).read_text(errors="replace")
        with open(LOG, "a") as log:
            log.write(f"--- {app_id} standbys={standbys}\n" + "\n".join(l for l in text.splitlines() if not l.startswith(("[", "\t", " "))) + "\n")
        return text
    finally:
        if proc.poll() is None:
            proc.kill()
        out.close()
        os.unlink(out.name)
        shutil.rmtree(state, ignore_errors=True)


def _drop_internal(t: Trial, app_id: str) -> None:
    try:
        names = [n for n in t.admin.list_topics(timeout=10).topics if n.startswith(app_id + "-")]
        if names:
            for f in t.admin.delete_topics(names).values():
                f.result(30)
        t.admin.delete_consumer_groups([app_id])[app_id].result(30)
    except Exception:
        pass


@trial("restoring-state")
def restoring_state(t: Trial, records: int = 1_000_000, phase2_at_s: float = 100) -> None:
    start = time.monotonic()
    src = t.topic("in", 1)
    p = t.producer(linger_ms=50, batch_size=512 * 1024, compression_type="lz4")
    for i in range(records):
        while True:
            try:
                p.produce(src, key=f"customer-{i:07d}", value="1")
                break
            except BufferError:
                p.poll(0.1)
    p.flush(120)
    t.set("records", records)
    for phase, standbys in (("no_standby", 0), ("standby", 1)):
        if phase == "standby":
            wait = phase2_at_s - (time.monotonic() - start)
            if wait > 0 and not t.sleep(wait):
                return
        dst = t.topic(f"out-{phase}", 1)
        app_id = f"trial-restoring-state-{phase}-{uuid.uuid4().hex[:6]}"
        try:
            text = _run(t, src, dst, app_id, standbys, records)
        finally:
            _drop_internal(t, app_id)
        if text is None:
            return
        m = re.search(r"first output after failover: (\d+) ms", text)
        restored = sum(int(n) for n in re.findall(r"^restored (\d+) records", text, re.M))
        if m:
            secs = int(m.group(1)) / 1000
            t.set(f"first_output_s_{phase}", secs)
            t.set("seconds_to_first_output", secs)
        t.set(f"restored_{phase}", restored)
