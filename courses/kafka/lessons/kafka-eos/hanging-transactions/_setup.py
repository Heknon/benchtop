"""Find the producer id of the transaction the seed left open (with the same CLI the learner
uses), so the checker can compare it with the one the script reports."""
import asyncio
import os
import subprocess
import tempfile
from pathlib import Path


async def setup(run, lc, lesson):
    conf = lc.admin.conf
    topic = run.topic("orders")

    def describe():
        with tempfile.NamedTemporaryFile("w", suffix=".properties", delete=False) as f:
            f.write("security.protocol=SASL_PLAINTEXT\nsasl.mechanism=SCRAM-SHA-512\n"
                    "sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required "
                    f'username="{conf["sasl.username"]}" password="{conf["sasl.password"]}";\n')
        try:
            out = subprocess.run([str(Path(lc.s.kafka_home) / "bin" / "kafka-transactions.sh"), "--bootstrap-server",
                                  conf["bootstrap.servers"], "--command-config", f.name, "describe-producers",
                                  "--topic", topic, "--partition", "0"],
                                 capture_output=True, text=True, timeout=60,
                                 env=os.environ | {"KAFKA_HEAP_OPTS": "-Xmx256m"}).stdout
        finally:
            os.unlink(f.name)
        for line in out.splitlines()[1:]:
            cols = line.split()
            if len(cols) >= 6 and cols[0].isdigit() and cols[5].isdigit():   # an open transaction
                return int(cols[0]), int(cols[5])
        raise RuntimeError(f"no open transaction found on {topic}: {out[:300]}")

    pid, start = await asyncio.to_thread(describe)
    run.seeded["hanging_pid"] = pid
    run.seeded["hanging_start"] = start
