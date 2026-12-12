#!/usr/bin/env python3
"""Check that each Kafka incident's fault produces the evidence its lesson grades.

For each incident: reset the scenario, wait until the evidence query's longest window has
forgotten earlier faults, grade a known-good evidence query (it must FAIL on a healthy
lab), apply the incident's fault directly (not through a drill, so no random delay), wait,
then grade it again (it must PASS). While the fault is live, a query that trips each of
the question's `mistakes` patterns, and the known-wrong queries in WRONG, must be refused.
The cause and mechanism answer keys are graded too. Takes 10 to 12 minutes per incident.

    python courses/kafka/scripts/test_incidents.py                    # all incidents
    python courses/kafka/scripts/test_incidents.py frozen-dashboard   # one

The `time` questions need a real drill (its fault time is random); start one from the
lesson page, or with POST /api/lessons/kafka-incidents/<slug>/start, to check those.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

import yaml

LAB = os.getenv("LAB_URL", "http://localhost:8000").rstrip("/")
COURSE = "kafka"
PACK = "kafka-incidents"
WAIT = int(os.getenv("WAIT_S", "180"))
ROOT = Path(__file__).resolve().parents[1] / "lessons" / PACK
OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

SOLUTIONS = {
    "frozen-dashboard": 'sum(kafka_partition_high_watermark{topic="ledger-entries"} - kafka_partition_last_stable_offset{topic="ledger-entries"})',
    "double-charges": 'sum(increase(kafka_group_rebalances_total{group="payments"}[5m]))',
    "one-tenant-behind": 'kafka_group_lag{group="payments", topic="orders"}',
    "missing-orders": 'sum by (group) (kafka_group_lag{topic="orders", group=~"notifications.*"})',
    "stuck-partition": 'kafka_group_lag{group="payments", topic="orders"}',
    "partner-orders-stuck": 'sum(rate(kafka_partition_high_watermark{topic="shipments"}[5m])) / sum(rate(orders_events_total{service="checkout", event=~"orders_web|orders_partner"}[5m]))',
    "silent-sink": 'sum(increase(kafka_partition_high_watermark{topic="shipments"}[5m])) - sum(increase(orders_warehouse_rows[5m]))',
}

# Plausible wrong answers that the mistake patterns do not cover. Each must be refused
# while the fault is live.
WRONG = {
    "missing-orders": ['max(kafka_group_lag{topic="orders"})'],
    "silent-sink": ['sum(increase(orders_warehouse_rows[5m]))'],
}

# One query per mistake pattern, built to match the pattern (and otherwise look sensible).
MISTAKE_QUERIES = {
    "provider_latency": "max(orders_provider_latency_ms)",
    "duplicate": 'sum(increase(orders_events_total{service="payments", event="duplicate_charges"}[5m]))',
    "kafka_group_lag": 'sum(kafka_group_lag{group="dashboard"})',
    "notifications-v2": 'sum by (group) (kafka_group_lag{topic="orders", group="notifications-v2"})',
    "log_start_offset": 'sum(kafka_partition_high_watermark{topic="ledger-entries"} - kafka_partition_log_start_offset{topic="ledger-entries"}) + 0 * sum(kafka_partition_last_stable_offset{topic="ledger-entries"})',
    "emails_sent": 'sum(rate(orders_events_total{service="notifications", event="emails_sent"}[2m])) + 0 * sum(kafka_group_lag{group="notifications"})',
    "orders_events_total": 'sum(rate(orders_events_total{service="payments", event="charged"}[2m])) + 0 * sum(kafka_group_lag{group="payments"})',
    "orders_import": 'sum(rate(kafka_partition_high_watermark{topic="shipments"}[5m])) / sum(rate(orders_events_total{service="checkout", event="orders_import"}[5m]))',
}


def call(path: str, body: dict | None = None, timeout: float = 120) -> dict:
    req = urllib.request.Request(LAB + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"content-type": "application/json"}, method="POST" if body is not None else "GET")
    with OPENER.open(req, timeout=timeout) as r:
        return json.load(r)


def front_matter(slug: str) -> dict:
    raw = (ROOT / slug / "lesson.md").read_text()
    return yaml.safe_load(re.match(r"^---\n(.*?)\n---\n", raw, re.S).group(1))


def answer(slug: str, qid: str, a: str) -> dict:
    return call(f"/api/lessons/{PACK}/{slug}/answer", {"question": qid, "answer": a})


def apply(step: dict) -> None:
    if "load" in step:
        call(f"/api/courses/{COURSE}/scenario/load", {"rps": step["load"]})
    for svc, faults in (step.get("set") or {}).items():
        call(f"/api/courses/{COURSE}/scenario/services/{svc}/chaos", faults)


def reset() -> None:
    call(f"/api/courses/{COURSE}/scenario/reset", {}, timeout=300)


def window_s(q: str) -> int:
    return max([0] + [int(n) * {"s": 1, "m": 60, "h": 3600}[u] for n, u in re.findall(r"\[(\d+)([smh])\]", q)])


def one(slug: str) -> tuple[bool, list[str]]:
    meta = front_matter(slug)
    questions = meta["quiz"]["questions"]
    evidence = next(q for q in questions if q.get("kind") == "query")
    notes: list[str] = []
    for q in questions:  # cause, mechanism: the key passes, every other option fails
        if "answer" in q and q.get("options"):
            if not answer(slug, q["id"], q["answer"])["correct"]:
                notes.append(f"answer key of {q['id']} rejected")
            for o in q["options"]:
                if o["id"] != q["answer"] and answer(slug, q["id"], o["id"])["correct"]:
                    notes.append(f"{q['id']}: wrong option {o['id']} accepted")
    sol = SOLUTIONS[slug]
    timeline = meta["incident"]["timeline"]
    reset()
    for step in timeline:
        if not step.get("fault"):
            apply(step)
    # Let earlier faults leave the query's window (a reset also restarts services: slack for that).
    time.sleep(max(150, window_s(sol)) + 90)
    baseline = answer(slug, evidence["id"], sol)
    for step in timeline:
        if step.get("fault"):
            apply(step)
    time.sleep(WAIT)
    during = answer(slug, evidence["id"], sol)
    if not during["correct"]:
        notes.append(f"the reference query failed during the fault: {during.get('explanation', '')[:200]}")
    if baseline["correct"]:
        notes.append("the reference query already passed before the fault")
    wrong = list(WRONG.get(slug, []))
    for m in evidence.get("mistakes", []):
        pat = m["pattern"]
        q = next((v for k, v in MISTAKE_QUERIES.items() if re.search(pat, v)), None)
        if q is None:
            q = next((v for v in [f"sum({sol})", sol.replace("payments", "notifications")] if re.search(pat, v)), None)
        if q is None:
            notes.append(f"no test query trips the mistake pattern {pat!r}")
        else:
            wrong.append(q)
    for q in wrong:
        r = answer(slug, evidence["id"], q)
        if r["correct"]:
            notes.append(f"wrong query accepted: {q}")
    reset()
    print(f"     baseline={baseline['correct']} during={during['correct']} wrong-refused={len(wrong) - sum('wrong query' in n for n in notes)}/{len(wrong)}", flush=True)
    return not notes, notes


def main() -> int:
    if os.getenv("LAB_USER") and os.getenv("LAB_PASSWORD"):
        call("/api/auth/login", {"username": os.environ["LAB_USER"], "password": os.environ["LAB_PASSWORD"]})
    wanted = set(sys.argv[1:]) or set(SOLUTIONS)
    missing = sorted(p.name for p in ROOT.iterdir() if (p / "lesson.md").exists() and p.name not in SOLUTIONS)
    failures = len(missing)
    for m in missing:
        print(f"FAIL {m}: no reference evidence query in SOLUTIONS", flush=True)
    for slug in SOLUTIONS:
        if slug not in wanted:
            continue
        t0 = time.time()
        try:
            ok, notes = one(slug)
        except Exception as e:
            ok, notes = False, [f"{type(e).__name__}: {e}"]
            reset()
        failures += not ok
        print(f"{'PASS' if ok else 'FAIL'} {slug} ({time.time() - t0:.0f} s)", flush=True)
        for n in notes:
            print("     " + n, flush=True)
    print(f"\n{failures} failing incident(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
