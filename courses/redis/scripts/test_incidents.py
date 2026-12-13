#!/usr/bin/env python3
"""Play each gigtix incident through the platform and answer every question from live data.

For each incident: start it through the API (the platform resets gigtix and runs the
lesson's timeline), grade the evidence query before the fault (it must fail), watch
gigtix's own stats until the fault is applied (that moment is the answer to the time
question), wait for the evidence to build up, then answer every question: the time
from what was observed, the multiple-choice questions from the answer key, the evidence
with a known-good query graded against VictoriaMetrics. Each question's plausible wrong
answer (a time at Start, a distractor, the wrong method of query) must be rejected.
Then stop the incident (which resets gigtix). Each incident takes 6 to 12 minutes.

    python scripts/test_incidents.py                 # every incident
    python scripts/test_incidents.py stampede        # one
    LAB_URL=http://localhost:8026 LAB_USER=ci LAB_PASSWORD=... GIGTIX_URL=http://localhost:8095 python scripts/test_incidents.py

GIGTIX_URL is read only to see when the fault was applied (gigtix's /svc/<svc>/_stats
lists a service's changed settings); everything graded goes through the platform.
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
GIGTIX = os.getenv("GIGTIX_URL", "http://localhost:8095").rstrip("/")
PACK = "redis-incidents"
COURSE = "redis"
LESSONS = Path(__file__).resolve().parents[1] / "lessons" / PACK

# A known-good evidence query per incident, and how long after the fault it needs.
# The two with the longest windows come first, so they don't wait for an earlier
# incident's fault to leave their window.
SOLUTIONS = {
    "lost-bookings": ('max_over_time(sum(redis_instance_info{role="primary"})[15m:15s])', 120),
    "stampede": ("max_over_time(sum(rate(gigtix_eventdb_queries_total[30s]))[10m:15s])", 170),
    "logged-out": ("sum(rate(redis_evicted_keys_total[2m]))", 240),
    "double-booked": ("histogram_quantile(0.99, sum by (le) (rate(gigtix_checkout_duration_seconds_bucket[5m])))", 120),
    "stuck-orders": ("sum(rate(gigtix_mailer_sent_total[5m])) / sum(rate(gigtix_bookings_total[5m]))", 200),
    "latency-spikes": ('histogram_quantile(0.99, sum by (le) (rate(gigtix_redis_command_duration_seconds_bucket{service="web"}[5m])))', 150),
    "double-charged": ("sum by (service) (increase(gigtix_redis_retries_total[5m]))", 120),
}

# Plausible wrong answers: each must be rejected while the fault is on.
MISTAKES = {
    "lost-bookings": ['sum(redis_instance_info{role="primary"})', 'max(count_over_time(redis_instance_info{role="primary"}[15m]))'],
    "stampede": [
        "max_over_time(gigtix_eventdb_queries_total[10m])",
        "sum(rate(gigtix_eventdb_queries_total[10m]))",
        "max_over_time(sum(rate(gigtix_eventdb_queries_total[2m]))[10m:15s])",
    ],
    "logged-out": ["sum(redis_evicted_keys_total)", "sum(rate(redis_expired_keys_total[2m]))"],
    "double-booked": [
        "histogram_quantile(0.5, sum by (le) (rate(gigtix_checkout_duration_seconds_bucket[5m])))",
        "histogram_quantile(0.99, sum by (le) (gigtix_checkout_duration_seconds_bucket))",
    ],
    "stuck-orders": ["sum(gigtix_mailer_sent_total) / sum(gigtix_bookings_total)"],
    "latency-spikes": [
        'histogram_quantile(0.5, sum by (le) (rate(gigtix_redis_command_duration_seconds_bucket{service="web"}[5m])))',
        'histogram_quantile(0.99, sum by (le) (gigtix_redis_command_duration_seconds_bucket{service="web"}))',
    ],
    "double-charged": ["sum by (service) (gigtix_redis_retries_total)", "sum by (service) (increase(gigtix_redis_errors_total[5m]))"],
}

# Slack for the gap between gigtix applying the fault and this script seeing it.
POLL_S = 2


class Client:
    def __init__(self) -> None:
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, path: str, body: dict | None = None, base: str = LAB) -> dict:
        req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"content-type": "application/json"}, method="POST" if body is not None else "GET")
        try:
            with self.opener.open(req, timeout=180) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{path}: HTTP {e.code} {e.read().decode()[:300]}") from None

    def login(self) -> None:
        user = os.getenv("LAB_USER")
        if not user:
            return
        body = {"username": user, "password": os.environ.get("LAB_PASSWORD", "")}
        try:
            self.call("/api/auth/login", body)
        except RuntimeError:
            self.call("/api/auth/signup", body)

    def answer(self, slug: str, question: str, value) -> dict:
        return self.call(f"/api/lessons/{PACK}/{slug}/answer", {"question": question, "answer": value})


def front_matter(slug: str) -> dict:
    return yaml.safe_load((LESSONS / slug / "lesson.md").read_text().split("---")[1])


def fault_step(meta: dict) -> dict:
    return next(s for s in meta["incident"]["timeline"] if s.get("fault"))


def fault_applied(c: Client, step: dict) -> bool:
    """True once gigtix reports every setting of the fault step as changed."""
    for svc, settings in step["set"].items():
        changed = c.call(f"/svc/{svc}/_stats", base=GIGTIX).get("chaos", {})
        for k, v in settings.items():
            if k in ("for_s", "ttl_s", "every_s", "stall_ms"):  # parameters, shown only when they differ from the default
                continue
            if changed.get(k) != v:
                return False
    return True


def windows_s(q: str) -> int:
    return max([int(n) * {"s": 1, "m": 60, "h": 3600}[u] for n, u in re.findall(r"\[(\d+)([smh])", q)] or [0])


def play(c: Client, slug: str, last_fault_end: float) -> tuple[bool, list[str]]:
    meta = front_matter(slug)
    questions = {q["id"]: q for q in meta["quiz"]["questions"]}
    query, wait_s = SOLUTIONS[slug]
    problems: list[str] = []

    # The baseline is graded about 2 minutes after Start; the evidence's window must not
    # still hold the previous incident's fault by then.
    cooldown = windows_s(query) + 30 - 120 - (time.time() - last_fault_end)
    if cooldown > 0:
        print(f"      waiting {cooldown:.0f} s for the previous fault to leave the {windows_s(query)} s window", flush=True)
        time.sleep(cooldown)

    act = c.call(f"/api/lessons/{PACK}/{slug}/start", {})
    started = act["started"]
    step = fault_step(meta)
    earliest = float(step["at"]["min"]) if isinstance(step["at"], dict) else float(step["at"])
    # Baseline: before the earliest possible fault, the evidence query must not pass.
    while time.time() < started + earliest - 15:
        time.sleep(POLL_S)
    if fault_applied(c, step):
        problems.append("the fault was already applied before its earliest time")
    if c.answer(slug, "evidence", query)["correct"]:
        problems.append("the evidence query already passes before the fault")

    deadline = started + (float(step["at"]["max"]) if isinstance(step["at"], dict) else earliest) + 60
    while not fault_applied(c, step):
        if time.time() > deadline:
            problems.append("the fault was never applied")
            return False, problems
        time.sleep(POLL_S)
    fault_at = time.time() - POLL_S / 2
    print(f"      fault applied {fault_at - started:.0f} s after Start", flush=True)

    # Time: what was observed must be accepted; pressing Start must not. (The platform
    # records the start once gigtix has answered the fault request, which can take a
    # few seconds after gigtix shows the setting.)
    time.sleep(10)
    got = c.answer(slug, "start", str(int(fault_at * 1000)))
    if not got["correct"]:
        problems.append(f"the observed fault start was rejected: {got['explanation']}")
    if c.answer(slug, "start", str(int(started * 1000)))["correct"]:
        problems.append("the time Start was pressed was accepted")

    # Multiple choice: the key is accepted, every distractor rejected.
    for qid, q in questions.items():
        if q.get("kind") or "options" not in q:
            continue
        if not c.answer(slug, qid, q["answer"])["correct"]:
            problems.append(f"{qid}: the answer key was rejected")
        for o in q["options"]:
            if str(o["id"]) != str(q["answer"]) and c.answer(slug, qid, o["id"])["correct"]:
                problems.append(f"{qid}: distractor {o['id']} was accepted")

    # Evidence: retry while the data builds up; then the wrong methods must fail.
    end = fault_at + wait_s + 240
    time.sleep(max(0.0, fault_at + wait_s - time.time()))
    while True:
        got = c.answer(slug, "evidence", query)
        if got["correct"] or time.time() > end:
            break
        time.sleep(20)
    print(f"      evidence {'accepted' if got['correct'] else 'rejected'} {time.time() - fault_at:.0f} s after the fault", flush=True)
    if not got["correct"]:
        problems.append(f"the known-good evidence query was rejected: {got['explanation']}")
    for wrong in MISTAKES.get(slug, []):
        res = c.answer(slug, "evidence", wrong)
        if res["correct"]:
            problems.append(f"a wrong query passed: {wrong}")
    return not problems, problems


def stop(c: Client) -> None:
    c.call(f"/api/courses/{COURSE}/activity/stop", {})
    # The platform's reset skips the load generator unless the course sets
    # scenario.reset_loadgen, and gigtix's web (its load generator) holds two faults.
    c.call(f"/api/courses/{COURSE}/scenario/services/web/chaos", {"reset": True})


def main() -> int:
    wanted = sys.argv[1:] or list(SOLUTIONS)
    unknown = [s for s in wanted if s not in SOLUTIONS]
    if unknown:
        print("unknown incident(s):", ", ".join(unknown))
        return 2
    c = Client()
    c.login()
    stop(c)
    failures = 0
    last_fault_end = 0.0
    for slug in wanted:
        print(f"... {slug}", flush=True)
        try:
            ok, problems = play(c, slug, last_fault_end)
        except Exception as e:  # report and go on with the next incident
            ok, problems = False, [f"{type(e).__name__}: {e}"]
        finally:
            try:
                stop(c)
            except Exception as e:
                print("      could not stop the incident:", e, flush=True)
            last_fault_end = time.time()
        failures += not ok
        print(f"{'PASS' if ok else 'FAIL'} {slug}", flush=True)
        for p in problems:
            print("     ", p, flush=True)
    print(f"\n{failures} failing incident(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
