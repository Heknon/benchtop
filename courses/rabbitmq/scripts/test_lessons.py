#!/usr/bin/env python3
"""Smoke-test lessons against a running lab.

For every code lesson: the solution must pass all checks, and the starter
must fail at least one (otherwise the exercise is a no-op). Task lessons: a
fresh workspace must fail a check, and running solution.sh in the console must
pass them all. Quizzes: the answer key (read from the lesson files) must be
accepted. Query lessons run their solution query.

    python scripts/test_lessons.py                       # all lessons, http://localhost:8000
    python scripts/test_lessons.py amqp/first-message    # just one
    LAB_URL=http://lab.example python scripts/test_lessons.py
    LAB_USER=ci LAB_PASSWORD=... python scripts/test_lessons.py   # labs with accounts
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import yaml
import time
import http.cookiejar
import urllib.request

LAB = os.getenv("LAB_URL", "http://localhost:8000").rstrip("/")
OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def call(path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(LAB + path, data=json.dumps(body).encode() if body is not None else None, headers={"content-type": "application/json"}, method="POST" if body is not None else "GET")
    with OPENER.open(req, timeout=240) as r:
        return json.load(r)


ROOT = Path(__file__).resolve().parents[1] / "plugins" / "lessons"


def front_matter(lid: str) -> dict:
    raw = (ROOT / lid / "lesson.md").read_text()
    m = re.match(r"^---\n(.*?)\n---\n", raw, re.S)
    return yaml.safe_load(m.group(1)) if m else {}


GRAFANA = os.getenv("GRAFANA_URL", "http://localhost:3000").rstrip("/")
# What a learner builds in Grafana for each backend-verified lesson.
DASH_EXPRS = ["sum(rate(rabbitmq_global_messages_received_total[1m]))", "sum(rate(rabbitmq_global_messages_delivered_total[1m]))",
              "sum(rate(rabbitmq_global_messages_redelivered_total[1m]))", "sum by (queue) (rabbitmq_detailed_queue_messages_ready)",
              "rabbitmq_process_resident_memory_bytes / rabbitmq_resident_memory_limit_bytes"]
ALERT_RULES = {"resource alarm": "max(rabbitmq_alarms_memory_used_watermark) + max(rabbitmq_alarms_free_disk_space_watermark)",
               "unroutable": "sum(rate(rabbitmq_global_messages_unroutable_dropped_total[5m]))",
               "redelivery": "sum(rate(rabbitmq_global_messages_redelivered_total[5m])) / sum(rate(rabbitmq_global_messages_delivered_total[5m]))",
               "no consumers": "sum by (queue) (rabbitmq_detailed_queue_messages_ready) > 0 unless sum by (queue) (rabbitmq_detailed_queue_consumers) > 0"}


def grafana(method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(GRAFANA + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"content-type": "application/json", "X-Disable-Provenance": "true"}, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


def grafana_task(lid: str) -> tuple[bool, list[str]]:
    """Backend-verified lessons: Verify fails on a clean Grafana, passes once the objects exist."""
    notes: list[str] = []
    before = call(f"/api/lessons/{lid}/verify", {})["checks"]
    if all(c["status"] == "pass" for c in before):
        notes.append("Verify already passes before anything was built; the task has nothing to do")
    ds = next(d for d in grafana("GET", "/api/datasources") if d["type"] == "prometheus")
    made: list[tuple[str, str]] = []
    try:
        if lid.endswith("/dashboard"):
            panels = [{"id": i + 1, "type": "timeseries", "title": e[:40], "gridPos": {"x": 0, "y": i * 8, "w": 24, "h": 8},
                       "datasource": {"type": "prometheus", "uid": ds["uid"]}, "targets": [{"refId": "A", "expr": e}]} for i, e in enumerate(DASH_EXPRS)]
            r = grafana("POST", "/api/dashboards/db", {"dashboard": {"title": "On call (test)", "panels": panels}, "overwrite": True})
            made.append(("dash", r["uid"]))
        else:
            folder = grafana("POST", "/api/folders", {"title": "lab-test-alerts"})
            made.append(("folder", folder["uid"]))
            for title, expr in ALERT_RULES.items():
                rule = grafana("POST", "/api/v1/provisioning/alert-rules", {
                    "title": f"RabbitMQ {title} (test)", "folderUID": folder["uid"], "ruleGroup": "lab-test", "condition": "B", "for": "1m",
                    "noDataState": "OK", "execErrState": "OK",
                    "data": [{"refId": "A", "datasourceUid": ds["uid"], "relativeTimeRange": {"from": 600, "to": 0}, "model": {"refId": "A", "expr": expr}},
                             {"refId": "B", "datasourceUid": "__expr__", "model": {"refId": "B", "type": "threshold", "expression": "A",
                                                                                   "conditions": [{"evaluator": {"type": "gt", "params": [0]}}]}}]})
                made.append(("rule", rule["uid"]))
        after = call(f"/api/lessons/{lid}/verify", {})["checks"]
        bad = [c for c in after if c["status"] != "pass"]
        notes += [f"solution ✗ {c['title']}: {c['detail']}" for c in bad]
    finally:
        for kind, uid in reversed(made):
            path = {"dash": f"/api/dashboards/uid/{uid}", "rule": f"/api/v1/provisioning/alert-rules/{uid}", "folder": f"/api/folders/{uid}"}[kind]
            try:
                grafana("DELETE", path)
            except Exception as e:  # leave a note, keep going
                notes.append(f"cleanup of {kind} {uid} failed: {e}")
    return not bad and not any("nothing to do" in n for n in notes), notes


def task(lid: str, lesson: dict) -> tuple[bool, list[str]]:
    notes = []
    call(f"/api/lessons/{lid}/workspace?reset=true", {})
    before = call(f"/api/lessons/{lid}/check", {})["checks"]
    if all(c["status"] == "pass" for c in before):
        notes.append("a fresh workspace already passes every check; the task has nothing to do")
    for raw in (lesson.get("solution") or {}).get("content", "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        may_fail = line.endswith("# may fail")
        if may_fail:
            line = line[: -len("# may fail")].rstrip()
        node = "rmq1"
        if line.startswith("@"):
            node, line = line[1:].split(" ", 1)
        if line.startswith("sleep "):
            time.sleep(float(line.split()[1]))
            continue
        r = call(f"/api/lessons/{lid}/console", {"line": line, "node": node})
        if r["code"] != 0 and not may_fail:
            notes.append(f"`{line}` exited {r['code']}: {r['output'].strip()[-300:]}")
    after = call(f"/api/lessons/{lid}/check", {})["checks"]
    bad = [c for c in after if c["status"] != "pass"]
    notes += [f"solution ✗ {c['title']}: {c['detail']}" for c in bad]
    return not bad and not any("nothing to do" in n for n in notes), notes


def quiz(lid: str) -> tuple[bool, list[str]]:
    meta = front_matter(lid)
    notes = []
    for i, q in enumerate((meta.get("quiz") or {}).get("questions", [])):
        if q.get("kind") in ("time", "outcome", "query") or "answer" not in q:
            continue
        ans = q["answer"]
        ans = [str({True: "yes", False: "no"}.get(a, a)) for a in ans] if isinstance(ans, list) else str({True: "yes", False: "no"}.get(ans, ans))
        r = call(f"/api/lessons/{lid}/answer", {"question": q.get("id", f"q{i}"), "answer": ans})
        if not r["correct"]:
            notes.append(f"answer key rejected for {q.get('id', f'q{i}')}: {r['explanation']}")
        wrong = next((o["id"] for o in q.get("options") or [] if str(o["id"]) not in (ans if isinstance(ans, list) else [ans])), None)
        if wrong is not None and not q.get("multiple"):
            r = call(f"/api/lessons/{lid}/answer", {"question": q.get("id", f"q{i}"), "answer": str(wrong)})
            if r["correct"]:
                notes.append(f"a wrong option ({wrong}) was accepted for {q.get('id', f'q{i}')}")
    return not notes, notes


def run(lesson: str, code: str) -> dict:
    run = call("/api/runs", {"lesson": lesson, "code": code})
    deadline = time.time() + 150
    while time.time() < deadline:
        time.sleep(1)
        snap = call(f"/api/runs/{run['id']}")
        if snap["status"] in ("done", "error"):
            return snap
    raise TimeoutError(lesson)


def main() -> int:
    wanted = set(sys.argv[1:])
    if os.getenv("LAB_USER"):
        call("/api/auth/login", {"username": os.environ["LAB_USER"], "password": os.environ.get("LAB_PASSWORD", "")})
    course = call("/api/course")
    failures = 0
    for pack in course:
        for module in pack["modules"]:
            for outline in module["lessons"]:
                lid = outline["id"]
                if wanted and lid not in wanted and pack["id"] not in wanted:
                    continue
                lesson = call(f"/api/lessons/{lid}")
                kind = lesson["kind"]
                if kind == "task":
                    fm = front_matter(lid)
                    only_backend = fm.get("checks") and all(c.get("type") == "backend" for c in fm["checks"])
                    ok, notes = grafana_task(lid) if only_backend else task(lid, lesson)
                    failures += not ok
                    print(f"{'PASS' if ok else 'FAIL'} {lid}")
                    for n in notes:
                        print(f"     {n}")
                elif kind == "quiz":
                    ok, notes = quiz(lid)
                    failures += not ok
                    print(f"{'PASS' if ok else 'FAIL'} {lid}")
                    for n in notes:
                        print(f"     {n}")
                elif kind in ("code", "config"):
                    if not lesson.get("solution"):
                        print(f"SKIP {lid}: no solution")
                        continue
                    sol = run(lid, lesson["solution"]["content"])
                    bad = [c for c in sol["checks"] if c["status"] != "pass"]
                    starter = run(lid, lesson["starter"]["content"]) if lesson.get("starter") else None
                    starter_fails = [c for c in (starter or {}).get("checks", []) if c["status"] != "pass"]
                    ok = not bad and (starter is None or starter_fails)
                    failures += not ok
                    print(f"{'PASS' if ok else 'FAIL'} {lid}")
                    for c in bad:
                        print(f"     solution ✗ {c['title']}: {c['detail']}")
                        if c["detail"].startswith("No") or "exit" in c["type"]:
                            print("       output:", " | ".join(o["text"] for o in sol["output"][-6:]))
                    if starter is not None and not starter_fails:
                        print("     starter passes every check; the exercise has nothing to do")
                    for c in starter_fails[:2]:
                        print(f"     starter  ✗ {c['title']}: {c['detail']}")
                elif lesson.get("manual_solution"):
                    print(f"  -  {lid} (solution needs a live value; check by hand)")
                elif kind == "query" and lesson.get("solution"):
                    q = lesson["query"]
                    staged = bool(front_matter(lid).get("scenario"))
                    if staged:  # the lesson injects its own fault; let a [2m] rate window fill
                        call(f"/api/lessons/{lid}/setup", {})
                        time.sleep(150)
                    try:
                        res = call("/api/query", {"backend": q["backend"], "language": q["language"], "query": lesson["solution"]["content"], "lesson": lid})
                    except Exception as e:  # backend not enabled
                        print(f"SKIP {lid}: {e}")
                        continue
                    if staged:
                        call("/api/scenario/reset", {})
                    bad = [c for c in res["checks"] if c["status"] != "pass"]
                    err = res["result"].get("error")
                    failures += bool(bad or err)
                    print(f"{'FAIL' if bad or err else 'PASS'} {lid}" + (f": {err}" if err else ""))
                    for c in bad:
                        print(f"     ✗ {c['title']}: {c['detail']}")
                else:
                    print(f"  -  {lid} ({kind})")
    print(f"\n{failures} failing lesson(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
