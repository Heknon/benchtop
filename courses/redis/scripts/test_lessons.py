#!/usr/bin/env python3
"""Smoke-test the Redis course's lessons against a running Benchtop.

Code and config lessons: the solution must pass every check and the starter
must fail at least one (otherwise the exercise has nothing to do). Quizzes:
the answer key must be accepted and a wrong option rejected. Incidents are
covered by test_incidents.py.

    python scripts/test_lessons.py                                   # every lesson, http://localhost:8000
    python scripts/test_lessons.py redis-foundations/first-keys      # one lesson
    python scripts/test_lessons.py redis-scale                       # one pack
    PARALLEL=2 LAB_USER=ci LAB_PASSWORD=... python scripts/test_lessons.py   # two learners at once (needs accounts)
    LAB_URL=http://lab.example LAB_USER=ci LAB_PASSWORD=... python scripts/test_lessons.py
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

LAB = os.getenv("LAB_URL", "http://localhost:8000").rstrip("/")
LESSONS = Path(__file__).resolve().parents[1] / "lessons"
PARALLEL = int(os.getenv("PARALLEL", "1"))


class Client:
    """One learner: their own cookie jar, so parallel runs are separate users."""

    def __init__(self, name: str):
        self.name = name
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(LAB + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"content-type": "application/json"}, method="POST" if body is not None else "GET")
        for attempt in range(60):
            try:
                with self.opener.open(req, timeout=240) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < 59:  # this learner's previous run is still being collected
                    time.sleep(1)
                    continue
                raise RuntimeError(f"{path}: HTTP {e.code} {e.read().decode()[:300]}") from None
        raise RuntimeError(path)

    def login(self) -> None:
        """Sign in as LAB_USER (LAB_USER1, LAB_USER2, ... with PARALLEL), creating the account if signup is open."""
        user = os.getenv("LAB_USER")
        if not user:
            return
        body = {"username": f"{user}{self.name}" if PARALLEL > 1 else user, "password": os.environ.get("LAB_PASSWORD", "")}
        try:
            self.call("/api/auth/login", body)
        except RuntimeError:
            self.call("/api/auth/signup", body)

    def run(self, lesson: str, code: str) -> dict:
        run = self.call("/api/runs", {"lesson": lesson, "code": code})
        deadline = time.time() + 240
        while time.time() < deadline:
            time.sleep(1)
            snap = self.call(f"/api/runs/{run['id']}")
            if snap["status"] in ("done", "error"):
                return snap
        raise TimeoutError(lesson)


def front_matter(lid: str) -> dict:
    raw = (LESSONS / lid / "lesson.md").read_text()
    m = re.match(r"^---\n(.*?)\n---\n", raw, re.S)
    return yaml.safe_load(m.group(1)) if m else {}


def yes_no(a):
    return str({True: "yes", False: "no"}.get(a, a))


def quiz(c: Client, lid: str) -> tuple[bool, list[str]]:
    notes = []
    for i, q in enumerate((front_matter(lid).get("quiz") or {}).get("questions", [])):
        if "answer" not in q:
            continue
        qid = q.get("id", f"q{i}")
        ans = [yes_no(a) for a in q["answer"]] if isinstance(q["answer"], list) else yes_no(q["answer"])
        r = c.call(f"/api/lessons/{lid}/answer", {"question": qid, "answer": ans})
        if not r["correct"]:
            notes.append(f"answer key rejected for {qid}: {r.get('explanation')}")
        wrong = next((o["id"] for o in q.get("options") or [] if str(o["id"]) not in (ans if isinstance(ans, list) else [ans])), None)
        if wrong is not None and not q.get("multiple"):
            if c.call(f"/api/lessons/{lid}/answer", {"question": qid, "answer": str(wrong)})["correct"]:
                notes.append(f"a wrong option ({wrong}) was accepted for {qid}")
    return not notes, notes


def code(c: Client, lid: str, lesson: dict) -> tuple[bool, list[str]]:
    notes = []
    sol = c.run(lid, lesson["solution"]["content"])
    bad = [k for k in sol.get("checks", []) if k["status"] != "pass"]
    if sol["status"] == "error":
        notes.append(f"solution run errored: {sol.get('error')}")
    for k in bad:
        notes.append(f"solution ✗ {k['title']}: {k['detail']}")
    if bad:
        notes.append("  output: " + " | ".join(o["text"] for o in sol.get("output", [])[-8:]))
    starter_fails = []
    if lesson.get("starter"):
        st = c.run(lid, lesson["starter"]["content"])
        starter_fails = [k for k in st.get("checks", []) if k["status"] != "pass"]
        if not starter_fails:
            notes.append("starter passes every check; the exercise has nothing to do")
        notes += [f"starter  ✗ {k['title']}: {k['detail']}" for k in starter_fails[:2]]
    ok = not bad and sol["status"] != "error" and (not lesson.get("starter") or bool(starter_fails))
    return ok, notes


def test(c: Client, lid: str) -> tuple[str, bool, list[str]]:
    lesson = c.call(f"/api/lessons/{lid}")
    kind = lesson["kind"]
    try:
        if kind == "quiz":
            return lid, *quiz(c, lid)
        if kind in ("code", "config"):
            if not lesson.get("solution"):
                return lid, False, ["no solution"]
            return lid, *code(c, lid, lesson)
        return lid, True, [f"({kind}: see test_incidents.py)"]
    except Exception as e:  # report and carry on
        return lid, False, [f"{type(e).__name__}: {e}"]


def main() -> int:
    wanted = set(sys.argv[1:])
    clients = [Client(str(i + 1)) for i in range(PARALLEL)]
    for c in clients:
        c.login()
    course = clients[0].call("/api/courses/redis")
    ids = [lesson["id"] for pack in course["packs_outline"] for module in pack["modules"] for lesson in module["lessons"]
           if not wanted or lesson["id"] in wanted or pack["id"] in wanted]
    failures = 0
    t0 = time.time()
    with ThreadPoolExecutor(PARALLEL) as pool:
        # Every learner runs every lesson, so PARALLEL=2 is two people working through the course side by side.
        futures = [pool.submit(lambda c=c: [test(c, lid) for lid in ids]) for c in clients]
        for n, f in enumerate(futures):
            for lid, ok, notes in f.result():
                failures += not ok
                print(f"{'PASS' if ok else 'FAIL'} {lid}" + (f"  [learner {n + 1}]" if PARALLEL > 1 else ""))
                for note in notes:
                    print(f"     {note}")
    print(f"\n{failures} failing lesson(s) in {time.time() - t0:.0f}s")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
