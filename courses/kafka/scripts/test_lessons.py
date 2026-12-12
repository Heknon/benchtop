#!/usr/bin/env python3
"""Smoke-test the Kafka course's lessons against a running lab.

Code and config lessons: the solution must pass every check and the starter must fail
at least one (otherwise the exercise is a no-op). Quizzes: every answer key is
submitted through the API and must be accepted, and a wrong option must be rejected.
Experiments and incidents have their own scripts (test_experiments.py, test_incidents.py).

    python courses/kafka/scripts/test_lessons.py                         # every lesson
    python courses/kafka/scripts/test_lessons.py kafka-basics            # one pack
    python courses/kafka/scripts/test_lessons.py kafka-basics/first-records
    LAB_URL=http://lab.example LAB_USER=ci LAB_PASSWORD=... python courses/kafka/scripts/test_lessons.py

Prints one line per lesson (with the run's duration) and the failing checks under it;
exits non-zero if any lesson failed. JSON results go to $RESULTS when set.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml

LAB = os.getenv("LAB_URL", "http://localhost:8000").rstrip("/")
COURSE = "kafka"
ROOT = Path(__file__).resolve().parents[1] / "lessons"
OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def call(path: str, body: dict | None = None, timeout: float = 240) -> dict:
    req = urllib.request.Request(LAB + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"content-type": "application/json"}, method="POST" if body is not None else "GET")
    with OPENER.open(req, timeout=timeout) as r:
        return json.load(r)


def front_matter(lid: str) -> dict:
    raw = (ROOT / lid / "lesson.md").read_text()
    m = re.match(r"^---\n(.*?)\n---\n", raw, re.S)
    return yaml.safe_load(m.group(1)) if m else {}


def run(lesson: str, code: str, limit: float = 300) -> dict:
    """Start a run and wait for it, retrying while another run of ours is still active."""
    for _ in range(30):
        try:
            started = call("/api/runs", {"lesson": lesson, "code": code})
            break
        except urllib.error.HTTPError as e:
            if e.code in (409, 429):
                time.sleep(3)
                continue
            raise RuntimeError(f"could not start: {e.code} {e.read().decode()[:200]}")
    else:
        raise RuntimeError("could not start: another run stayed active")
    deadline = time.time() + limit
    while time.time() < deadline:
        time.sleep(1)
        snap = call(f"/api/runs/{started['id']}")
        if snap["status"] in ("done", "error"):
            return snap
    raise TimeoutError(lesson)


def failing(snap: dict) -> list[dict]:
    return [c for c in snap.get("checks") or [] if c["status"] != "pass"]


def code_lesson(lid: str, lesson: dict) -> tuple[bool, list[str], dict]:
    notes: list[str] = []
    t0 = time.time()
    sol = run(lid, lesson["solution"]["content"])
    sol_s = time.time() - t0
    bad = failing(sol)
    if not sol.get("checks"):
        notes.append("the solution run produced no checks")
    notes += [f"solution ✗ {c['title']}: {(c.get('detail') or '')[:300]}" for c in bad]
    if bad or sol.get("exit_code") not in (0, None):
        tail = [o["text"] for o in (sol.get("output") or [])[-8:]]
        if tail:
            notes.append("solution output tail: " + " | ".join(tail)[-600:])
    starter_fails: list[dict] = []
    if lesson.get("starter"):
        st = run(lid, lesson["starter"]["content"])
        starter_fails = failing(st)
        if not starter_fails:
            notes.append("the starter passes every check: the exercise has nothing to do")
    ok = bool(sol.get("checks")) and not bad and (not lesson.get("starter") or bool(starter_fails))
    return ok, notes, {"solution_s": round(sol_s, 1), "starter_fails": [c["title"] for c in starter_fails]}


def quiz(lid: str) -> tuple[bool, list[str]]:
    meta = front_matter(lid)
    pack, slug = lid.split("/")
    notes: list[str] = []
    for i, q in enumerate((meta.get("quiz") or {}).get("questions", [])):
        if q.get("kind") in ("time", "outcome", "query", "ratio", "value") or "answer" not in q:
            continue
        qid = q.get("id", f"q{i}")
        ans = q["answer"]
        norm = lambda a: str({True: "yes", False: "no"}.get(a, a))  # noqa: E731 - YAML booleans as ids
        ans = [norm(a) for a in ans] if isinstance(ans, list) else norm(ans)
        r = call(f"/api/lessons/{pack}/{slug}/answer", {"question": qid, "answer": ans})
        if not r.get("correct"):
            notes.append(f"answer key rejected for {qid}: {r.get('explanation', '')[:200]}")
        keys = ans if isinstance(ans, list) else [ans]
        wrong = next((str(o["id"]) for o in q.get("options") or [] if str(o["id"]) not in keys), None)
        if wrong is not None and not q.get("multiple"):
            r = call(f"/api/lessons/{pack}/{slug}/answer", {"question": qid, "answer": wrong})
            if r.get("correct"):
                notes.append(f"a wrong option ({wrong}) was accepted for {qid}")
    return not notes, notes


def main() -> int:
    wanted = set(sys.argv[1:])
    if os.getenv("LAB_USER"):
        call("/api/auth/login", {"username": os.environ["LAB_USER"], "password": os.environ.get("LAB_PASSWORD", "")})
    course = call(f"/api/courses/{COURSE}")
    results: list[dict] = []
    failures = 0
    for pack in course["packs_outline"]:
        for module in pack["modules"]:
            for outline in module["lessons"]:
                lid = outline["id"]
                if wanted and lid not in wanted and pack["id"] not in wanted:
                    continue
                if lid.startswith("zz-"):
                    continue
                lesson = call(f"/api/lessons/{lid}")
                kind = lesson["kind"]
                extra: dict = {}
                try:
                    if kind in ("code", "config", "task"):
                        if not lesson.get("solution"):
                            print(f"SKIP {lid}: no solution", flush=True)
                            continue
                        ok, notes, extra = code_lesson(lid, lesson)
                    elif kind == "quiz":
                        ok, notes = quiz(lid)
                    elif kind in ("experiment", "incident"):
                        ok, notes = quiz(lid)  # the static questions; the rest are in their own scripts
                    else:
                        print(f"SKIP {lid}: kind {kind}", flush=True)
                        continue
                except Exception as e:  # keep going: one broken lesson must not hide the others
                    ok, notes = False, [f"{type(e).__name__}: {e}"]
                failures += not ok
                took = f" ({extra['solution_s']} s)" if extra.get("solution_s") is not None else ""
                print(f"{'PASS' if ok else 'FAIL'} {lid}{took}", flush=True)
                for n in notes:
                    print(f"     {n}", flush=True)
                results.append({"lesson": lid, "kind": kind, "ok": ok, "notes": notes} | extra)
    if os.getenv("RESULTS"):
        Path(os.environ["RESULTS"]).write_text(json.dumps(results, indent=1))
    print(f"\n{len(results)} lessons, {failures} failing")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
