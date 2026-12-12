#!/usr/bin/env python3
"""Submit a lesson's solution and/or starter through the API and print the checks.

    python courses/kafka/scripts/run_lesson.py kafka-basics/first-records [--starter|--solution|--both] [--file X] [-v]

Exit code 0 when the solution passes every check and the starter fails at least one
(with --both), or when the chosen file passes (--solution) / fails (--starter).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

COURSE = Path(__file__).resolve().parent.parent


def source(lesson: str, which: str) -> str:
    d = COURSE / "lessons" / lesson
    for f in sorted(d.glob(f"{which}.*")):
        return f.read_text()
    raise SystemExit(f"{lesson}: no {which} file")


def submit(api: str, lesson: str, code: str, verbose: bool, timeout: float = 300) -> dict:
    r = httpx.post(f"{api}/api/runs", json={"lesson": lesson, "code": code}, timeout=30)
    r.raise_for_status()
    run_id = r.json()["id"]
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(1)
        snap = httpx.get(f"{api}/api/runs/{run_id}", timeout=30).json()
        if snap["status"] in ("done", "error") and not any(c["status"] == "pending" for c in snap["checks"]):
            break
    if verbose:
        for o in snap.get("output", [])[-60:]:
            print(f"    {o['stream'][:6]:6} {o['text'][:220]}")
    return snap


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("lesson")
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--starter", action="store_true")
    g.add_argument("--solution", action="store_true")
    g.add_argument("--file")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    which = ["starter"] if a.starter else ["solution"] if a.solution else [] if a.file else ["solution", "starter"]
    ok = True
    results = {}
    for w in which or ["file"]:
        code = Path(a.file).read_text() if a.file else source(a.lesson, w)
        t0 = time.time()
        snap = submit(a.api, a.lesson, code, a.verbose)
        passed = [c for c in snap["checks"] if c["status"] == "pass"]
        failed = [c for c in snap["checks"] if c["status"] != "pass"]
        results[w] = {"failed": [c["id"] for c in failed], "seconds": round(time.time() - t0)}
        print(f"{a.lesson} {w}: {len(passed)}/{len(snap['checks'])} pass, exit {snap.get('exit_code')}, {time.time() - t0:.0f}s")
        for c in snap["checks"]:
            print(f"  [{c['status']:4}] {c['id']}: {c['detail'][:300]}")
        if w == "solution":
            ok &= not failed and bool(snap["checks"])
        elif w == "starter":
            ok &= bool(failed)
    if a.json:
        print(json.dumps(results))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
