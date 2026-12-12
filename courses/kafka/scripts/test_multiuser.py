#!/usr/bin/env python3
"""Two learners on one lab, at the same time.

Needs the API in accounts mode with sign-up open and a fresh user database, so that the
first sign-up (this script's throwaway admin) is the only admin:

    BENCHTOP_AUTH=accounts LAB_URL=http://localhost:8000 python courses/kafka/scripts/test_multiuser.py

Checks:
  1. alice and bob run the same lesson at once; both are graded (solution passes for one,
     starter fails for the other), and each run has its own Kafka user and topic prefix.
  2. Neither can read the other's run (404), and each sees only their own topics.
  3. alice changes a scenario service from the drawer; bob sees that alice did it.
  4. alice starts an experiment; bob cannot start or stop one while it runs, and is told whose it is.
Exits non-zero on any failure.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

LAB = os.getenv("LAB_URL", "http://localhost:8000").rstrip("/")
ROOT = Path(__file__).resolve().parents[1] / "lessons"
LESSON = "kafka-basics/first-records"
EXPERIMENT = "kafka-basics/retention"
FAILURES: list[str] = []


class Client:
    def __init__(self, name: str):
        self.name = name
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, path: str, body: dict | None = None, timeout: float = 120) -> dict:
        req = urllib.request.Request(LAB + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"content-type": "application/json"}, method="POST" if body is not None else "GET")
        with self.opener.open(req, timeout=timeout) as r:
            return json.load(r)

    def status(self, path: str, body: dict | None = None) -> tuple[int, str]:
        try:
            self.call(path, body)
            return 200, ""
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()[:300]

    def signup(self) -> None:
        pw = secrets.token_urlsafe(12)
        self.call("/api/auth/signup", {"username": self.name, "password": pw, "display_name": self.name.capitalize()})

    def run(self, code: str, limit: float = 240) -> dict:
        started = self.call("/api/runs", {"lesson": LESSON, "code": code})
        deadline = time.time() + limit
        while time.time() < deadline:
            time.sleep(1)
            snap = self.call(f"/api/runs/{started['id']}")
            if snap["status"] in ("done", "error"):
                return snap
        raise TimeoutError(self.name)


def check(ok: bool, what: str) -> None:
    print(f"{'PASS' if ok else 'FAIL'} {what}", flush=True)
    if not ok:
        FAILURES.append(what)


def main() -> int:
    meta = Client("x").call("/api/meta")
    if meta["auth"] == "open":
        print("The API is in open mode (everyone is one user); start it with BENCHTOP_AUTH=accounts.")
        return 2
    suffix = secrets.token_hex(3)
    Client(f"setup{suffix}").signup()  # the first account becomes admin; learners come after it
    alice, bob = Client(f"alice{suffix}"), Client(f"bob{suffix}")
    alice.signup()
    bob.signup()

    # 1. The same lesson at the same time.
    solution = (ROOT / LESSON / "solution.py").read_text()
    starter = (ROOT / LESSON / "starter.py").read_text()
    snaps: dict[str, dict] = {}

    def go(c: Client, code: str) -> None:
        try:
            snaps[c.name] = c.run(code)
        except Exception as e:  # noqa: BLE001 — reported as a failure below
            snaps[c.name] = {"status": "error", "error": repr(e)}

    threads = [threading.Thread(target=go, args=(alice, solution)), threading.Thread(target=go, args=(bob, starter))]
    t0 = time.time()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    a, b = snaps[alice.name], snaps[bob.name]
    print(f"     both runs finished in {time.time() - t0:.1f} s")
    a_checks = [c["status"] for c in a.get("checks") or []]
    b_checks = [c["status"] for c in b.get("checks") or []]
    check(bool(a_checks) and all(s == "pass" for s in a_checks), f"alice's solution passes all checks while bob runs ({a_checks})")
    check(bool(b_checks) and any(s != "pass" for s in b_checks), f"bob's starter fails a check while alice runs ({b_checks})")
    ta, tb = a.get("topics") or [], b.get("topics") or []
    pa = ta[0].split(".")[0] + "." if ta else ""
    pb = tb[0].split(".")[0] + "." if tb else ""
    check(bool(pa) and bool(pb) and pa != pb and not set(ta) & set(tb), f"the runs have their own topics ({ta}, {tb})")

    # 2. Isolation of runs and cluster views.
    check(bob.status(f"/api/runs/{a['id']}")[0] == 404, "bob cannot read alice's run (404)")
    check(alice.status(f"/api/runs/{b['id']}")[0] == 404, "alice cannot read bob's run (404)")
    a_topics = [t["name"] for t in (a.get("cluster") or {}).get("topics", [])]
    check(all(not pb or pb not in n for n in a_topics), f"alice's cluster view holds none of bob's topics ({a_topics})")

    # 3. A drawer change is attributed.
    svc = "payments"
    alice.call(f"/api/courses/kafka/scenario/services/{svc}/chaos", {"provider_latency_ms": 400})
    seen = bob.call("/api/courses/kafka/scenario")
    changed = next((s.get("changed") for s in seen["services"] if s["id"] == svc), None) or {}
    check(changed.get("by") == alice.name.capitalize(), f"bob sees that alice changed {svc} ({changed})")
    alice.call(f"/api/courses/kafka/scenario/reset", {})
    seen = bob.call("/api/courses/kafka/scenario")
    check(not any(s.get("changed") for s in seen["services"]), "after alice's reset, bob sees no changed service")

    # 4. One experiment at a time, and whose it is.
    pack, slug = EXPERIMENT.split("/")
    alice.call(f"/api/lessons/{pack}/{slug}/start", {})
    code, body = bob.status(f"/api/lessons/{pack}/{slug}/start", {})
    check(code == 409 and alice.name.capitalize() in body, f"bob cannot start an experiment during alice's, and is told it is hers ({code}: {body[:120]})")
    cur = bob.call("/api/courses/kafka/activity").get("current") or {}
    check(cur.get("by") == alice.name.capitalize(), f"bob's activity view names alice ({cur.get('by')})")
    code, body = bob.status("/api/courses/kafka/activity/stop", {})
    check(code == 403, f"bob cannot stop alice's experiment ({code}: {body[:120]})")
    alice.call("/api/courses/kafka/activity/stop", {})
    time.sleep(2)
    cur = bob.call("/api/courses/kafka/activity").get("current")
    check(not cur or cur.get("status") in ("aborted", "done", "stopped"), f"after alice stops it, nothing holds the scenario ({(cur or {}).get('status')})")
    alice.call("/api/courses/kafka/scenario/reset", {})

    print(f"\n{len(FAILURES)} failure(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
