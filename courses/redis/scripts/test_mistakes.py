#!/usr/bin/env python3
"""Grade realistic learner mistakes (must fail, naming the mistake) and valid
alternatives (must pass) for every code lesson of the Redis course.

Each file in ``scripts/mistakes/`` is ``<pack>__<lesson>__<name>.py`` (``.conf`` for
config lessons) and starts
with one header line:

    # expect: fail <regex>     at least one failing check's message matches <regex>
    # expect: pass             every check passes (an equally valid alternative)

followed by a second comment line saying what the mistake is. Quizzes are
covered by test_lessons.py and incident evidence by test_incidents.py.

    python scripts/test_mistakes.py                       # all
    python scripts/test_mistakes.py redis-scale           # files whose name contains the text
    LAB_URL=http://localhost:8011 LAB_USER=ci LAB_PASSWORD=... python scripts/test_mistakes.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_lessons import Client  # noqa: E402  (same API client and sign-in)

HERE = Path(__file__).parent / "mistakes"
HEADER = re.compile(r"#\s*expect:\s*(pass|fail)\s*(.*)")


def cases(wanted: list[str]) -> list[tuple[Path, str, str, str]]:
    out = []
    for f in sorted([*HERE.glob("*.py"), *HERE.glob("*.conf")]):
        if wanted and not any(w in f.name for w in wanted):
            continue
        pack, lesson, _ = f.stem.split("__", 2)
        first = f.read_text().splitlines()[0]
        m = HEADER.match(first)
        if not m:
            raise SystemExit(f"{f.name}: first line must be '# expect: pass' or '# expect: fail <regex>'")
        out.append((f, f"{pack}/{lesson}", m.group(1), m.group(2).strip()))
    return out


def main() -> int:
    todo = cases(sys.argv[1:])
    client = Client("")
    client.login()
    bad = 0
    for f, lesson, expect, pattern in todo:
        snap = client.run(lesson, f.read_text())
        checks = snap.get("checks") or []
        failing = [c for c in checks if c.get("status") != "pass"]
        messages = " | ".join(f"{c.get('title') or ''}: {c.get('detail') or ''}" for c in failing)
        if expect == "pass":
            ok = bool(checks) and not failing and snap["status"] == "done"
            why = "passes" if ok else f"should pass, failed: {messages or snap.get('error')}"
        else:
            ok = bool(failing) and (not pattern or re.search(pattern, messages, re.I | re.S) is not None)
            why = (f"fails: {messages[:160]}" if ok else
                   "should fail, passed" if not failing else f"fails but not with /{pattern}/: {messages[:300]}")
        bad += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {f.name}: {why}", flush=True)
    print(f"\n{len(todo)} case(s), {bad} wrong")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
