"""kafka-eos/dual-writes: a service that writes an order row to its database and then
produces the order's event (or the other way round), killed at random moments.

A child process plays the service: for each order it commits a row to a SQLite table and
produces an event with acks=all and waits for it (`flush`), in the order the phase says.
The trial SIGKILLs the child every 1-3 s (random) and starts a fresh one, for `phase_s`
seconds, then compares the table with the topic. Phase 1 writes the database first
(`db-first`), phase 2 produces first (`produce-first`). It publishes, at the end of each
phase:

- `mismatched`: orders in exactly one of the two places, in the phase just measured;
- `rows_without_events`, `events_without_rows`: the two kinds separately;
- `orders`: orders in at least one place; `kills`: how many times the child was killed;
- `phase`: 1 while db-first runs, 2 while produce-first runs;
- `mismatched_db_first`, `mismatched_produce_first`: per phase, kept for the record.
"""

from __future__ import annotations

import json
import os
import random
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time

from confluent_kafka import TopicPartition

from . import Trial, trial

CHILD = r"""
import json, sqlite3, sys
from confluent_kafka import Producer
conf, db, topic, mode, start = json.loads(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])
con = sqlite3.connect(db)
con.execute("CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY)")
con.commit()
p = Producer(conf | {"acks": "all", "linger.ms": 0})
i = start
while True:
    oid = f"o-{i}"
    if mode == "db-first":
        con.execute("INSERT INTO orders VALUES (?)", (oid,)); con.commit()
        p.produce(topic, key=oid, value=oid); p.flush(10)
    else:
        p.produce(topic, key=oid, value=oid); p.flush(10)
        con.execute("INSERT INTO orders VALUES (?)", (oid,)); con.commit()
    i += 1
"""


def _events(t: Trial, topic: str) -> set[str]:
    c = t.consumer()
    tp = TopicPartition(topic, 0)
    lo, hi = c.get_watermark_offsets(tp, timeout=10)
    seen: set[str] = set()
    if hi > lo:
        c.assign([TopicPartition(topic, 0, lo)])
        deadline = time.time() + 30
        pos = lo
        while pos < hi and time.time() < deadline:
            for m in c.consume(500, timeout=1.0):
                if m.error():
                    continue
                seen.add(m.value().decode())
                pos = m.offset() + 1
    c.close()
    return seen


def _phase(t: Trial, mode: str, phase_s: float, kill_min_s: float, kill_max_s: float) -> dict | None:
    topic = t.topic(f"orders-{mode}", 1)
    workdir = tempfile.mkdtemp(prefix="dual-writes-")
    db = os.path.join(workdir, "shop.db")
    kills, start, end = 0, 0, time.time() + phase_s
    while time.time() < end and not t.stop.is_set():
        child = subprocess.Popen([sys.executable, "-c", CHILD, json.dumps(t.conf), db, topic, mode, str(start)],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t.sleep(random.uniform(kill_min_s, kill_max_s))
        child.send_signal(signal.SIGKILL)   # the pod dies: no cleanup, no flush, no rollback
        child.wait(10)
        kills += 1
        start += 1_000_000                   # the next start takes fresh order ids
    if t.stop.is_set():
        return None
    rows = {r[0] for r in sqlite3.connect(db).execute("SELECT id FROM orders")} if os.path.exists(db) else set()
    events = _events(t, topic)
    return {"rows_without_events": len(rows - events), "events_without_rows": len(events - rows),
            "orders": len(rows | events), "kills": kills}


@trial("dual-writes")
def dual_writes(t: Trial, phase_s: float = 25, kill_min_s: float = 1, kill_max_s: float = 3) -> None:
    for code, mode in ((1, "db-first"), (2, "produce-first")):
        t.set("phase", code)
        res = _phase(t, mode, phase_s, kill_min_s, kill_max_s)
        if res is None:
            return
        mismatched = res["rows_without_events"] + res["events_without_rows"]
        for k, v in res.items():
            t.set(k, v)
        t.set("mismatched", mismatched)
        t.set(f"mismatched_{mode.replace('-', '_')}", mismatched)
