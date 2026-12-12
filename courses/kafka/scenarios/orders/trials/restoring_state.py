"""kafka-streams/restoring-state: how long a Streams app takes to write its first output
after the instance that owned a stateful task leaves, without and with a standby replica.

The trial writes `records` records with distinct keys to a one-partition topic, then runs
`java/RestoreTrial.java` twice on fresh application ids. Instance A counts every record
into a store, so the store's changelog holds `records` entries (about 24 MB for 1M).
Run one, `num.standby.replicas = 0`: A leaves the group and instance B starts as its
replacement with an empty state directory, so B restores the whole changelog. Run two,
`num.standby.replicas = 1`: B runs next to A with a standby copy, then A leaves. The
trial puts a consumer byte-rate quota (`restore_bytes_per_s`) on B's restore consumer
client id for the run and removes it afterwards; it stands in for the restore bandwidth
of a production store of many GB.

Published: `seconds_to_first_output` (the steady-state metric; it holds the latest run's
value), `first_output_s_no_standby`, `first_output_s_standby`, `restored_no_standby` and
`restored_standby` (changelog records B read before taking over), `records` and
`restore_bytes_per_s`. The second run starts `phase2_at_s` after the trial starts.
Measured here (1M records, 2 MB/s, phase2_at_s 90): 13.98 s and 13.75 s without a
standby, published at T+49-50 s; 3.79 s and 3.84 s with one, published at T+144-156 s.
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


def _quota(t: Trial, client_id: str, rate: int | None) -> None:
    """Set (rate) or remove (None) a consumer byte-rate quota on one client id, as admin."""
    home = os.environ.get("KAFKA_HOME", "/opt/kafka")
    with tempfile.NamedTemporaryFile("w", prefix="trial-restoring-state-", suffix=".properties", delete=False) as f:
        f.write("security.protocol=SASL_PLAINTEXT\nsasl.mechanism=SCRAM-SHA-512\n"
                "sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required "
                f'username="{t.conf["sasl.username"]}" password="{t.conf["sasl.password"]}";\n')
    change = ["--add-config", f"consumer_byte_rate={rate}"] if rate else ["--delete-config", "consumer_byte_rate"]
    env = dict(os.environ, KAFKA_HEAP_OPTS="-Xmx128m")
    try:
        for attempt in range(3):
            r = subprocess.run([f"{home}/bin/kafka-configs.sh", "--bootstrap-server", t.conf["bootstrap.servers"], "--command-config", f.name,
                                "--entity-type", "clients", "--entity-name", client_id, "--alter", *change],
                               capture_output=True, text=True, timeout=60, env=env)
            if r.returncode == 0:
                return
            time.sleep(2)
        raise RuntimeError(f"kafka-configs failed: {r.stderr.strip()[-200:]}")
    finally:
        os.unlink(f.name)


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


@trial("restoring-state")
def restoring_state(t: Trial, records: int = 1_000_000, restore_bytes_per_s: int = 2_000_000, phase2_at_s: float = 90) -> None:
    start = time.monotonic()
    src = t.topic("in", 1)
    outs = {phase: t.topic(f"out-{phase}", 1) for phase in ("no_standby", "standby")}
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
    t.set("restore_bytes_per_s", restore_bytes_per_s)
    for phase, standbys in (("no_standby", 0), ("standby", 1)):
        if phase == "standby":
            wait = phase2_at_s - (time.monotonic() - start)
            if wait > 0 and not t.sleep(wait):
                return
        app_id = f"trial-restoring-state-{phase}-{uuid.uuid4().hex[:6]}"
        # B's restore consumer reads the changelog (restoration and standby updates); the quota
        # stands in for the bandwidth a production store of many GB would need.
        restore_client = f"{app_id}-b-StateUpdater-1-restore-consumer"  # the state updater thread owns it
        _quota(t, restore_client, restore_bytes_per_s)
        try:
            text = _run(t, src, outs[phase], app_id, standbys, records)
        finally:
            try:
                _quota(t, restore_client, None)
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
