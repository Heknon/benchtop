#!/usr/bin/env python3
"""Run each Kafka experiment end to end and check it produces what its questions grade.

For every experiment lesson: reset the scenario, start the experiment, wait for it to
finish, then
- the run must finish (`done`, or `aborted` by its own steady-state guard) with samples
  in every phase;
- the `outcome` question must give the outcome EXPECT lists (or, failing that, the one
  the lesson's own `expect:` names), and some outcome must be accepted;
- every `value`/`ratio` question must land in exactly one of its options (printed, so the
  prose can be checked against the real number), and in the option its `expect:` names
  when it has one.

    python courses/kafka/scripts/test_experiments.py                              # all
    python courses/kafka/scripts/test_experiments.py kafka-consuming/scaling-a-group

Experiments share the scenario, so they run one at a time; a full pass takes about
two minutes per experiment. Exits non-zero if any failed; JSON goes to $RESULTS when set.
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

# The outcome each experiment reaches on a healthy lab, when the lesson's prose depends on it.
EXPECT: dict[str, str] = {
    "kafka-consuming/scaling-a-group": "rejected",
}


def call(path: str, body: dict | None = None, timeout: float = 240) -> dict:
    req = urllib.request.Request(LAB + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"content-type": "application/json"}, method="POST" if body is not None else "GET")
    with OPENER.open(req, timeout=timeout) as r:
        return json.load(r)


def login() -> None:
    user, pw = os.getenv("LAB_USER"), os.getenv("LAB_PASSWORD")
    if user and pw:
        call("/api/auth/login", {"username": user, "password": pw})


def front_matter(lid: str) -> dict:
    raw = (ROOT / lid / "lesson.md").read_text()
    m = re.match(r"^---\n(.*?)\n---\n", raw, re.S)
    return yaml.safe_load(m.group(1)) if m else {}


def experiments() -> list[str]:
    course = call(f"/api/courses/{COURSE}")
    out = []
    for pack in course["packs_outline"]:
        if pack["id"].startswith("zz-"):
            continue
        for module in pack.get("modules", []):
            for l in module["lessons"]:
                if l.get("kind") == "experiment":
                    out.append(l["id"])
    return out


def grade(lid: str, qid: str, answer: str) -> dict:
    pack, slug = lid.split("/")
    return call(f"/api/lessons/{pack}/{slug}/answer", {"question": qid, "answer": answer})


def wait_idle(limit: float = 600) -> None:
    """Another experiment or drill (someone else's) holds the scenario: wait for it."""
    deadline = time.time() + limit
    while time.time() < deadline:
        cur = call(f"/api/courses/{COURSE}/activity").get("current")
        if not cur or cur.get("status") != "running":
            return
        time.sleep(10)
    raise TimeoutError("the scenario stayed busy")


def one(lid: str) -> tuple[bool, list[str], dict]:
    meta = front_matter(lid)
    pack, slug = lid.split("/")
    notes: list[str] = []
    wait_idle()
    call(f"/api/courses/{COURSE}/scenario/reset", {})
    time.sleep(10)
    try:
        act = call(f"/api/lessons/{pack}/{slug}/start", {})
    except urllib.error.HTTPError as e:
        return False, [f"could not start: {e.code} {e.read().decode()[:200]}"], {}
    print(f"  .. {lid}: running {act['ends'] - act['started']:.0f} s", flush=True)
    while True:
        time.sleep(5)
        cur = call(f"/api/courses/{COURSE}/activity?lesson={lid}")
        if cur.get("current") is None or cur["current"].get("lesson") != lid or cur["current"].get("status") != "running":
            act = cur.get("last") or cur.get("current") or {}
            break
    if act.get("status") not in ("done", "aborted"):
        notes.append(f"run ended {act.get('status')}: {act.get('reason')}")
    samples = act.get("samples") or []
    # A lab trial's value (keys moved, records skipped) exists only while the trial runs, so a
    # trial experiment has samples during inject only. Every other experiment needs all phases.
    exp = meta.get("experiment") or {}
    trial = any(isinstance(v, dict) and "trial" in v for v in (exp.get("inject") or {}).values()) or any(
        isinstance(v, dict) and "trial" in v for st in exp.get("steps") or [] for v in (st.get("faults") or {}).values())
    for ph in act.get("phases") or []:
        vals = [v for t, v in samples if ph["start"] <= t / 1000 < ph["end"]]
        mean = round(sum(vals) / len(vals), 2) if vals else None
        print(f"     {ph['name']:<9} n={len(vals):<3} mean={mean}", flush=True)
        if not vals and not (trial and ph["name"] != "inject"):
            notes.append(f"no samples in {ph['name']}")
    extra: dict = {"status": act.get("status"), "answers": {}}
    for q in (meta.get("quiz") or {}).get("questions", []):
        kind = q.get("kind")
        if kind == "outcome":
            got = [o["id"] for o in q["options"] if grade(lid, q["id"], o["id"])["correct"]]
            print(f"     outcome: {got}", flush=True)
            extra["answers"]["outcome"] = got
            want = EXPECT.get(lid) or q.get("expect")
            if len(got) != 1:
                notes.append(f"outcome accepted {got or 'nothing'}")
            elif want and got[0] != want:
                notes.append(f"outcome {got[0]}, the lesson expects {want}")
        elif kind in ("value", "ratio", "time"):
            hits = []
            for o in q["options"]:
                r = grade(lid, q["id"], o["id"])
                if r["correct"]:
                    hits.append((o["id"], r.get("explanation", "")))
            shown = ", ".join(h[0] for h in hits) or "none"
            print(f"     {kind} {q['id']}: {shown}  {hits[0][1][-70:] if hits else ''}", flush=True)
            extra["answers"][q["id"]] = [h[0] for h in hits]
            if len(hits) != 1:
                notes.append(f"{q['id']} matched {shown}")
            elif q.get("expect") and hits[0][0] != q["expect"]:
                notes.append(f"{q['id']} gave {hits[0][0]}, the prose expects {q['expect']}")
        elif "answer" in q and not grade(lid, q["id"], q["answer"])["correct"]:
            notes.append(f"answer key of {q['id']} rejected")
    return not notes, notes, extra


def main() -> int:
    login()
    wanted = set(sys.argv[1:])
    results, failures = [], 0
    for lid in experiments():
        if wanted and lid not in wanted and lid.split("/")[0] not in wanted:
            continue
        t0 = time.time()
        try:
            ok, notes, extra = one(lid)
        except Exception as e:  # keep going: one broken experiment should not hide the rest
            ok, notes, extra = False, [f"{type(e).__name__}: {e}"], {}
        failures += not ok
        print(f"{'PASS' if ok else 'FAIL'} {lid} ({time.time() - t0:.0f} s)", flush=True)
        for n in notes:
            print("     " + n, flush=True)
        results.append({"lesson": lid, "ok": ok, "notes": notes} | extra)
    call(f"/api/courses/{COURSE}/scenario/reset", {})
    if os.getenv("RESULTS"):
        Path(os.environ["RESULTS"]).write_text(json.dumps(results, indent=2))
    print(f"\n{len(results)} experiment(s), {failures} failing")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
