#!/usr/bin/env python3
"""Grade known learner mistakes (must fail) and valid alternatives (must pass).

A lesson whose checks pass a realistic wrong program teaches nothing: the learner sees
green and moves on. Each file in scripts/mistakes/ is a whole submission for one lesson,
named `<pack>__<lesson>__<what>.<ext>` (ext: py, java, sh, properties, json, yaml). Files
listed in ALTERNATIVES are other correct ways to solve the lesson and must pass; every
other file must fail at least one check. The first line of each file is a comment that
says what the mistake is.

    python courses/kafka/scripts/test_mistakes.py                 # all
    python courses/kafka/scripts/test_mistakes.py idempotence     # files/lessons matching

Needs a running lab (LAB_URL, default http://localhost:8000; LAB_USER/LAB_PASSWORD when
the lab has accounts). Exits non-zero on any unexpected result.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

LAB = os.getenv("LAB_URL", "http://localhost:8000").rstrip("/")
HERE = Path(__file__).parent / "mistakes"
EXTS = {".py", ".java", ".sh", ".properties", ".json", ".yaml"}
OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

# Valid alternatives: these must PASS.
ALTERNATIVES: set[str] = set()
if (HERE / "alternatives.txt").exists():
    ALTERNATIVES = {l.split("#")[0].strip() for l in (HERE / "alternatives.txt").read_text().splitlines() if l.split("#")[0].strip()}


def call(path: str, body: dict | None = None, timeout: float = 240) -> dict:
    req = urllib.request.Request(LAB + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"content-type": "application/json"}, method="POST" if body is not None else "GET")
    with OPENER.open(req, timeout=timeout) as r:
        return json.load(r)


def grade(lesson: str, code: str, limit: float = 300) -> dict:
    for _ in range(40):
        try:
            started = call("/api/runs", {"lesson": lesson, "code": code})
            break
        except urllib.error.HTTPError as e:
            if e.code in (409, 429):
                time.sleep(3)
                continue
            raise
    else:
        raise RuntimeError("another run stayed active")
    deadline = time.time() + limit
    while time.time() < deadline:
        time.sleep(1)
        snap = call(f"/api/runs/{started['id']}")
        if snap["status"] in ("done", "error"):
            return snap
    raise TimeoutError(lesson)


def main() -> int:
    if os.getenv("LAB_USER") and os.getenv("LAB_PASSWORD"):
        call("/api/auth/login", {"username": os.environ["LAB_USER"], "password": os.environ["LAB_PASSWORD"]})
    wanted = sys.argv[1:]
    bad = total = 0
    for f in sorted(HERE.iterdir()):
        if f.suffix not in EXTS or f.name.count("__") < 2:
            continue
        pack, slug, _ = f.name.split("__", 2)
        lesson = f"{pack}/{slug}"
        if wanted and not any(w in f.name for w in wanted):
            continue
        want = "pass" if f.name in ALTERNATIVES else "fail"
        total += 1
        try:
            snap = grade(lesson, f.read_text())
        except Exception as e:
            bad += 1
            print(f"BAD {lesson:44} {f.name:60} {type(e).__name__}: {e}")
            continue
        checks = snap.get("checks") or []
        got = "pass" if checks and all(c["status"] == "pass" for c in checks) else "fail"
        first = next((c for c in checks if c["status"] != "pass"), None)
        ok = got == want
        bad += not ok
        line = f"{'ok ' if ok else 'BAD'} {lesson:44} {f.name:60} {got} (want {want})"
        if first:
            line += f"\n      {first.get('title', '')}: {(first.get('detail') or '')[:160]}"
        elif not checks:
            line += "\n      no checks ran; output tail: " + " | ".join(o["text"] for o in (snap.get("output") or [])[-4:])[-200:]
        print(line, flush=True)
    print(f"\n{total} case(s), {bad} unexpected")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
