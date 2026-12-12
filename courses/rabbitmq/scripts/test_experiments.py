#!/usr/bin/env python3
"""Run each experiment end to end and check it produces what its questions grade.

For every experiment lesson: start it, wait for it to finish, then
- the run must finish (not stopped by an internal error) with samples in every phase;
- the `outcome` question must match EXPECT (when listed);
- every `ratio` question must land in one of its options (prints which, so the
  prose can be checked against real numbers).

    python scripts/test_experiments.py                         # all experiments
    python scripts/test_experiments.py classic-queues/failover # one
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

LAB = os.getenv("LAB_URL", "http://localhost:8000").rstrip("/")

# The outcome each experiment should reach on a healthy lab.
EXPECT = {
    "classic-queues/home-node": "held",
    "classic-queues/failover": "held",
    "classic-queues/promotion": "rejected",
    "operations/partitions": "rejected",  # confirms stall until net_ticktime
    "operations/memory-alarm": "rejected",
    "operations/disk-alarm": "rejected",
    "scale/credit-flow": "rejected",
    "scale/backlog-headroom": "held",
}


def call(path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(LAB + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"content-type": "application/json"}, method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def lessons() -> list[dict]:
    out = []
    for pack in call("/api/course"):
        for mod in pack.get("modules", []):
            for l in mod.get("lessons", []):
                if l.get("kind") == "experiment":
                    out.append(l)
    return out


def main() -> int:
    import yaml

    wanted = set(sys.argv[1:])
    failures = 0
    for l in lessons():
        lid = l["id"]
        if wanted and lid not in wanted:
            continue
        pack, slug = lid.split("/")
        meta = yaml.safe_load(open(os.path.join(os.path.dirname(__file__), "..", "plugins", "lessons", pack, slug, "lesson.md")).read().split("---")[1])
        try:
            act = call(f"/api/lessons/{pack}/{slug}/start", {})
        except urllib.error.HTTPError as e:
            print(f"FAIL {lid}: could not start: {e.read().decode()[:200]}")
            failures += 1
            continue
        total = act["ends"] - act["started"]
        print(f"  .. {lid}: running {total:.0f} s", flush=True)
        while True:
            time.sleep(5)
            cur = call(f"/api/activity?lesson={lid}")
            done = cur.get("current") is None or cur["current"].get("status") != "running"
            if done:
                act = cur.get("last") or cur.get("current") or {}
                break
        notes = []
        if act.get("status") not in ("done", "aborted"):
            notes.append(f"run ended {act.get('status')}: {act.get('reason')}")
        samples = act.get("samples") or []
        for ph in act.get("phases") or []:
            vals = [v for t, v in samples if ph["start"] <= t / 1000 < ph["end"]]
            mean = sum(vals) / len(vals) if vals else None
            print(f"     {ph['name']:<9} n={len(vals):<3} mean={mean if mean is None else round(mean, 2)}", flush=True)
            if not vals:
                notes.append(f"no samples in {ph['name']}")
        for q in (meta.get("quiz") or {}).get("questions", []):
            if q.get("kind") == "outcome":
                got = None
                for opt in q["options"]:
                    if call(f"/api/lessons/{pack}/{slug}/answer", {"question": q["id"], "answer": opt["id"]})["correct"]:
                        got = opt["id"]
                print(f"     outcome: {got}", flush=True)
                if lid in EXPECT and got != EXPECT[lid]:
                    notes.append(f"outcome {got}, expected {EXPECT[lid]}")
            elif q.get("kind") == "ratio":
                hit = None
                for opt in q["options"]:
                    r = call(f"/api/lessons/{pack}/{slug}/answer", {"question": q["id"], "answer": opt["id"]})
                    if r["correct"]:
                        hit = (opt["id"], r["explanation"])
                print(f"     ratio {q['id']}: {hit[0] if hit else 'none'}  {hit[1][-60:] if hit else ''}", flush=True)
                if not hit:
                    notes.append(f"ratio {q['id']} matched no option")
                elif q.get("expect") and hit[0] != q["expect"]:
                    notes.append(f"ratio {q['id']} gave {hit[0]}, prose expects {q['expect']}")
        failures += bool(notes)
        print(f"{'FAIL' if notes else 'PASS'} {lid}" + (": " + "; ".join(notes) if notes else ""), flush=True)
        time.sleep(20)
    print(f"\n{failures} failing experiment(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
