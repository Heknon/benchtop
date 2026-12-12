#!/usr/bin/env python3
"""Check that each incident's fault produces the evidence its lesson asks for.

Applies the incident's timeline directly (the fault right away, later steps at
their relative times), waits, then grades a known-good evidence query through
the lesson's answer endpoint. Before the fault the same query must fail, and
known-wrong queries must fail during it. Takes a few minutes per incident.

    python scripts/test_incidents.py              # all incidents
    python scripts/test_incidents.py hot-node     # one
"""

from __future__ import annotations

import json
import re
import os
import sys
import time
import urllib.request

LAB = os.getenv("LAB_URL", "http://localhost:8000").rstrip("/")
WAIT = int(os.getenv("WAIT_S", "90"))
PACK = "incidents"

SOLUTIONS = {
    "poison-pill": "sum(rate(rabbitmq_channel_messages_redelivered_total[2m]))",
    "publishers-hang": "max by (node) (rabbitmq_alarms_memory_used_watermark)",
    "missing-emails": 'sum(rate(pipeline_processed_total{role="email"}[2m])) / sum(rate(pipeline_processed_total{role="billing"}[2m]))',
    "backlog-wont-drain": 'sum(rabbitmq_detailed_queue_messages_unacked{queue="shipping"})',
    "hot-node": "sum by (node) (rate(rabbitmq_connections_opened_total[1m]))",
    "lost-after-patch": 'sum(increase(pipeline_processed_total{role="email"}[10m])) - sum(increase(pipeline_processed_total{role="billing"}[10m]))',
    "periodic-reconnects": 'sum(increase(pipeline_duplicates_total{role="billing"}[5m]))',
    "minute-of-not-found": 'min_over_time(up{job="rabbitmq", node="rmq3"}[10m])',
}

# Plausible wrong answers. Each must be rejected while the fault is active.
MISTAKES = {
    "poison-pill": ['sum(rate(pipeline_redelivered_total{role="billing"}[2m]))', "sum(rabbitmq_channel_messages_redelivered_total)"],
    "publishers-hang": ["max by (node) (rabbitmq_alarms_free_disk_space_watermark)"],
    "missing-emails": ['sum(pipeline_processed_total{role="email"}) / sum(pipeline_processed_total{role="billing"})'],
    "backlog-wont-drain": ['sum(rabbitmq_detailed_queue_messages_ready{queue="shipping"})'],
    "hot-node": ["sum by (node) (rabbitmq_connections)", "sum by (node) (rabbitmq_connections_opened_total)"],
    "lost-after-patch": ['sum(rate(pipeline_processed_total{role="email"}[10m])) - sum(rate(pipeline_processed_total{role="billing"}[10m]))'],
    "minute-of-not-found": ['up{job="rabbitmq", node="rmq3"}'],
}


def call(path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(LAB + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"content-type": "application/json"}, method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def answer(slug: str, q: str) -> dict:
    return call(f"/api/lessons/{PACK}/{slug}/answer", {"question": "evidence", "answer": q})


def apply(step: dict) -> None:
    if "load" in step:
        call("/api/scenario/load", {"rps": step["load"]})
    for svc, faults in (step.get("set") or {}).items():
        call(f"/api/scenario/services/{svc}/chaos", faults)


def main() -> int:
    import yaml

    root = os.path.join(os.path.dirname(__file__), "..", "plugins", "lessons", PACK)
    wanted = set(sys.argv[1:]) or set(SOLUTIONS)
    failures = 0
    for slug in SOLUTIONS:
        if slug not in wanted:
            continue
        meta = yaml.safe_load(open(os.path.join(root, slug, "lesson.md")).read().split("---")[1])
        timeline = meta["incident"]["timeline"]
        call("/api/scenario/reset", {})
        call("/api/scenario/load", {"rps": 40})
        # Let the evidence query's longest window forget the previous drill before
        # sampling the baseline (at least 150 s, the earliest a lesson's fault comes), plus slack for the reset to drain.
        windows = [int(n) * {"s": 1, "m": 60, "h": 3600}[u] for n, u in re.findall(r"\[(\d+)([smh])\]", SOLUTIONS[slug])]
        time.sleep(max([150, *windows]) + 120)
        baseline = answer(slug, SOLUTIONS[slug])
        fault_i = next(i for i, s in enumerate(timeline) if s.get("fault"))
        for step in timeline[:fault_i]:
            apply(step)
        time.sleep(max(20.0, float(timeline[fault_i].get("after", 0))))
        apply(timeline[fault_i])
        for step in timeline[fault_i + 1:]:
            time.sleep(float(step.get("after", 0)))
            apply(step)
        time.sleep(WAIT)
        during = answer(slug, SOLUTIONS[slug])
        passed_wrong = [q for q in MISTAKES.get(slug, []) if answer(slug, q)["correct"]]
        call("/api/scenario/reset", {})
        call("/api/scenario/load", {"rps": 40})
        ok = during["correct"] and not baseline["correct"] and not passed_wrong
        failures += not ok
        print(f"{'PASS' if ok else 'FAIL'} {slug}: during={during['correct']} baseline={baseline['correct']}", flush=True)
        if not during["correct"]:
            print("     ", during["explanation"], flush=True)
        if baseline["correct"]:
            print("      the evidence query already passed before the fault", flush=True)
        for q in passed_wrong:
            print("      wrong query passed:", q, flush=True)
        time.sleep(30)
    print(f"\n{failures} failing incident(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
