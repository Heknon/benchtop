"""The adapter spike: submit a run, read what it did, inject one scenario fault, see its
evidence, reset, and see the evidence go. Runs against a lab started with lab.sh.

    python courses/kafka/scripts/spike.py [--api http://127.0.0.1:8000] [--vm http://127.0.0.1:18428]
"""

import argparse
import subprocess
import sys
import time
from pathlib import Path

import httpx

ap = argparse.ArgumentParser()
ap.add_argument("--api", default="http://127.0.0.1:8000")
ap.add_argument("--vm", default="http://127.0.0.1:18428")
a = ap.parse_args()
here = Path(__file__).parent
api = httpx.Client(base_url=a.api, timeout=150)


def lso_stuck() -> str:
    """Lag of the read_committed dashboard group, and whether the LSO trails the high watermark."""
    q = lambda e: httpx.get(f"{a.vm}/api/v1/query", params={"query": e}).json()["data"]["result"]
    lag = q('sum(kafka_group_lag{group="dashboard",topic="ledger-entries"})')
    gap = q('sum(kafka_partition_high_watermark{topic="ledger-entries"}) - sum(kafka_partition_last_stable_offset{topic="ledger-entries"})')
    v = lambda r: r[0]["value"][1] if r else "none"
    return f"dashboard lag {v(lag)}, high watermark minus last stable offset {v(gap)}"


print("1. submit: kafka-basics/first-records, solution then starter")
out = subprocess.run([sys.executable, str(here / "run_lesson.py"), "kafka-basics/first-records", "--api", a.api], capture_output=True, text=True)
print(out.stdout.strip())
print("\n2. observe the scenario before the fault:", lso_stuck())
print("\n3. inject ledger-txn-hang:", api.post("/api/courses/kafka/scenario/services/ledger/chaos", json={"hang": True}).json().get("ok"))
time.sleep(40)
print("   evidence after 40 s:", lso_stuck())
print("\n4. reset:", api.post("/api/courses/kafka/scenario/reset").json())
time.sleep(30)
print("   after 30 s:", lso_stuck())
