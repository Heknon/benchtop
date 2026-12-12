"""Incident suite: run each incident's (and the experiment's) faults against the kestrel scenario,
then check every evidence question with a reference command, the way a learner would answer.

Run with the lab's environment and the API server stopped (it shares the scenario directory):

    cd server && . lab.env && python ../scripts/incident_suite.py [lesson ids]

Timelines are compressed: steps run in order with short waits, not at their random times.

For each incident it also checks:
  * on the healthy system, before the faults, every reference evidence command must FAIL
    (so an always-true query can't pass);
  * the fault start the drill records (what `kind: time` answers are graded against) matches
    what the system itself shows: the CI run's start, the Lease's creation, the first dip.
"""

from __future__ import annotations

import asyncio
import calendar
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from tf_lab.cluster import Cluster  # noqa: E402
from tf_lab.config import Settings  # noqa: E402
from tf_lab.lessons import Registry  # noqa: E402
from tf_lab.scenario import Scenario  # noqa: E402

# Reference answers: evidence question id -> (command, seconds to wait after the faults).
REFERENCE: dict[str, dict[str, str]] = {
    "terraform-incidents/payments-permission-denied": {"evidence": "grep -rn uid-range ci/runs"},
    "terraform-incidents/capacity-dips": {"evidence": "terraform plan -no-color -var-file=prod.tfvars"},
    "terraform-incidents/stuck-lock": {"evidence": "oc get lease -n tf-state lock-tfstate-default-kestrel -o yaml"},
    "terraform-incidents/legacy-cleanup": {"evidence": "grep -rn must ci/runs"},
    "terraform-incidents/staging-in-prod": {"evidence": "grep -rn -A1 'workspace:  default' ci/runs"},
    "terraform-incidents/hardening-503": {"evidence": "oc get networkpolicy -n kestrel-shop"},
    "terraform-incidents/config-not-live": {"reached": "oc get configmap web-config -n kestrel-shop -o yaml"},
}
# Extra checks on the live system after the faults: (description, console command, regex).
# Extra checks on the live system after the faults: (description, console command, regex).
# Each confirms a quiz answer against the system, not the answer key. A regex starting with
# `!` must NOT match (whatever the exit code).
SYMPTOMS: dict[str, list[tuple[str, str, str]]] = {
    "terraform-incidents/payments-permission-denied": [
        ("cause: payments crashes on the ledger file", "oc logs -n kestrel-payments deploy/web --tail=5", r"Permission denied"),
        ("change: the commit that touched providers.tf is the labels change", "git log -1 --format=%s -- providers.tf", r"Label namespaces"),
        ("change: ignore_annotations is gone", "grep -c ignore_annotations providers.tf", r"!^[1-9]"),
    ],
    "terraform-incidents/capacity-dips": [
        ("origin: an HPA exists on the cluster", "oc get hpa -n kestrel-shop", r"\bweb\b"),
        ("origin: no HPA in the repository", "git grep -n horizontal_pod_autoscaler", r"!horizontal_pod_autoscaler"),
        ("cause: CI plans set replicas back", "grep -rn 'replicas' ci/runs", r'replicas\s+=\s+"?\d+"? -> "?2"?'),
    ],
    "terraform-incidents/stuck-lock": [
        ("CI now fails on the lock", "grep -rln 'Error acquiring the state lock' ci/runs", r"ci/runs/"),
        ("holder: the killed run's log ends abruptly", "grep -rl 'runner lost' ci/runs", r"ci/runs/"),
        ("holder: the Lease names an apply", "oc get lease -n tf-state lock-tfstate-default-kestrel -o yaml", r"OperationTypeApply"),
    ],
    "terraform-incidents/legacy-cleanup": [
        ("shop namespace recreated", "oc get ns kestrel-shop", r"kestrel-shop"),
        ("cause: index shift replaced later projects", "grep -rn 'must be replaced' ci/runs", r"project\[\d\]\S* must be replaced"),
        ("duration: the cleanup run failed creating namespaces", "grep -rn 'Error' ci/runs", r"[Nn]amespace"),
    ],
    "terraform-incidents/staging-in-prod": [
        ("prod runs 2.0", "oc get deployment web -n kestrel-shop -o jsonpath={.spec.template.spec.containers[0].image}", r":2\.0$"),
        ("cause: a run in default with staging.tfvars", "grep -rn -A1 'workspace:  default' ci/runs", r"var-file:\s+staging\.tfvars"),
    ],
    "terraform-incidents/hardening-503": [
        ("cause: default deny exists", "oc get networkpolicy default-deny -n kestrel-shop", r"default-deny"),
        ("cause: the allow rule admits only the same namespace", "oc get networkpolicy -n kestrel-shop -o yaml", r"podSelector: \{\}"),
        ("change: the module bump commit", "git log --oneline", r"SEC-212"),
    ],
    "terraform-incidents/config-not-live": [
        ("pods exist", "oc get pods -n kestrel-shop -l app=web -o jsonpath={.items[0].metadata.name}", r"web-"),
        ("cause: the ConfigMap has the new value", "oc get configmap web-config -n kestrel-shop -o yaml", r"checkout-v2=on"),
        ("cause: env comes from env_from", "oc get deployment web -n kestrel-shop -o yaml", r"configMapRef"),
    ],
    "openshift/replace-downtime": [
        ("storefront replaced web", "oc get deployment -n kestrel-shop", r"storefront"),
        ("why: the rename planned a destroy-then-create", "grep -rn 'must be replaced' ci/runs", r"kubernetes_deployment_v1\.web must be replaced"),
    ],
}
# Where the system itself shows the fault start, for checking the drill's recorded start.
#   ("ci", None): the CI run the fault step triggered (its `started:` header)
#   ("lease", name): creation time of the state lock Lease
#   ("dip", target): first non-2xx traffic sample;  ("replicas-drop", None): first drop in ready replicas
START_SOURCE = {
    "terraform-incidents/payments-permission-denied": ("ci", None),
    "terraform-incidents/capacity-dips": ("replicas-drop", None),
    "terraform-incidents/stuck-lock": ("lease", "lock-tfstate-default-kestrel"),
    "terraform-incidents/legacy-cleanup": ("dip", "shop"),
    "terraform-incidents/staging-in-prod": ("ci", None),
    "terraform-incidents/hardening-503": ("ci", None),  # 503s need an enforcing CNI; the change itself is the CI run
    "terraform-incidents/config-not-live": ("ci", None),
}
WAIT_AFTER = {"terraform-incidents/capacity-dips": 30, "terraform-incidents/payments-permission-denied": 25, "terraform-incidents/stuck-lock": 30,
              "terraform-incidents/legacy-cleanup": 10, "openshift/replace-downtime": 10}


async def real_start(sc: Scenario, lesson_id: str, runs_before: int, t_fault: float) -> float | None:
    kind, arg = START_SOURCE.get(lesson_id, (None, None))
    if kind == "ci":
        for run in sc.runs[runs_before:]:
            log = (sc.repo / "ci" / "runs" / f"{run['n']:04d}.log").read_text()
            m = re.search(r"^# started:\s+(\S+)", log, re.M)
            if m and not run["title"].startswith("docs:"):
                return calendar.timegm(time.strptime(m.group(1), "%Y-%m-%dT%H:%M:%SZ"))
    elif kind == "lease":
        code, out = await sc.oc("get", "lease", "-n", "tf-state", arg, "-o", "jsonpath={.metadata.creationTimestamp}")
        if code == 0 and out.strip():
            return calendar.timegm(time.strptime(out.strip(), "%Y-%m-%dT%H:%M:%SZ"))
    elif kind == "dip":
        bad = [r[0] for r in sc.samples.get(arg, []) if r[0] >= t_fault - 120 and not (200 <= r[1] < 400)]
        return min(bad) if bad else None
    elif kind == "replicas-drop":
        prev = None
        for t, n in sc.replicas:
            if prev is not None and n < prev and t >= t_fault - 120:
                return t
            prev = n
    return None


async def evidence_questions(lesson):
    return [q for q in (lesson.meta.get("quiz") or {}).get("questions") or [] if q.get("kind") == "evidence"]


async def run_one(sc: Scenario, lesson) -> list[str]:
    fails: list[str] = []
    spec = lesson.meta.get(lesson.kind) or {}
    print(f"== {lesson.id}")
    # Healthy system first: the reference evidence must not pass before the fault.
    for q in await evidence_questions(lesson):
        cmd = REFERENCE.get(lesson.id, {}).get(q["id"])
        if cmd:
            ok, _ = await sc.evidence(q, cmd)
            print(f"   {'X  ' if ok else 'ok '} healthy: evidence {q['id']} fails before the fault")
            if ok:
                fails.append(f"{lesson.id}: evidence {q['id']} passes on a healthy system: {cmd}")
    started = time.time()
    runs_before = len(sc.runs)
    t_fault = None
    if lesson.kind == "experiment":
        steps = [{"set": spec.get("inject") or {}}] + list(spec.get("steps") or [])
    else:
        steps = spec.get("timeline") or []
    for step in steps:
        if step.get("set"):
            print(f"   fault {list(step['set'])}")
            await sc.apply(step["set"])
        if step.get("fault") and t_fault is None:
            t_fault = time.time()  # where the drill records fault_started: right after the step's apply
        if step.get("set"):
            await asyncio.sleep(3)
    await asyncio.sleep(WAIT_AFTER.get(lesson.id, 5))
    tq = next((q for q in (lesson.meta.get("quiz") or {}).get("questions") or [] if q.get("kind") == "time"), None)
    if tq and t_fault:
        real = await real_start(sc, lesson.id, runs_before, t_fault)
        tol = float(tq.get("tolerance_s", 45))
        if real is None:
            fails.append(f"{lesson.id}: couldn't find the real fault start ({START_SOURCE.get(lesson.id)})")
            print("   X   start time: no real start found")
        else:
            off = t_fault - real
            ok = abs(off) <= tol
            print(f"   {'ok ' if ok else 'X  '} start time: drill records {off:+.0f}s from the system's own start (tolerance {tol:.0f}s)")
            if not ok:
                fails.append(f"{lesson.id}: recorded fault start is {off:+.0f}s from the real start")
    if lesson.kind == "experiment":
        dips = [r for r in sc.samples["shop"] if r[0] >= started and not (200 <= r[1] < 400)]
        print(f"   shop non-2xx samples during the releases: {len(dips)}")
        if not dips:
            fails.append(f"{lesson.id}: no downtime observed (the experiment's point)")
    if lesson.id == "terraform-incidents/config-not-live" and t_fault:
        code, out = await sc.oc("get", "pods", "-n", "kestrel-shop", "-l", "app=web", "-o", "jsonpath={.items[*].status.startTime}")
        starts = [calendar.timegm(time.strptime(x, "%Y-%m-%dT%H:%M:%SZ")) for x in out.split()]
        real = await real_start(sc, lesson.id, runs_before, t_fault)
        ok = bool(starts) and real is not None and max(starts) < real
        print(f"   {'ok ' if ok else 'X  '} proof: every pod started before the CI run that changed the ConfigMap")
        if not ok:
            fails.append(f"{lesson.id}: pod startTimes {out!r} not all before the change at {real}")
    for desc, cmd, rx in SYMPTOMS.get(lesson.id, []):
        r = await sc.console(cmd)
        if rx.startswith("!"):
            ok = not re.search(rx[1:], r["output"], re.M)
        else:
            ok = r["code"] == 0 and re.search(rx, r["output"], re.M)
        print(f"   {'ok ' if ok else 'X  '} symptom: {desc}")
        if not ok:
            fails.append(f"{lesson.id}: symptom '{desc}' not seen: {r['output'][-300:]}")
    for q in await evidence_questions(lesson):
        cmd = REFERENCE.get(lesson.id, {}).get(q["id"])
        if not cmd:
            fails.append(f"{lesson.id}: no reference command for evidence question {q['id']}")
            continue
        if q.get("must_match") and not re.search(q["must_match"], cmd):
            fails.append(f"{lesson.id}: reference command doesn't match must_match")
        ok, why = False, ""
        for _ in range(4):  # a plan can collide with a CI run's lock
            ok, why = await sc.evidence(q, cmd)
            if ok:
                break
            await asyncio.sleep(8)
        print(f"   {'ok ' if ok else 'X  '} evidence {q['id']}: {cmd}")
        if not ok:
            fails.append(f"{lesson.id}: evidence {q['id']} failed: {why}")
    for t in sc.loops:
        t.cancel()
    t0 = time.time()
    await sc.reset()
    print(f"   reset: {sc.detail} in {time.time() - t0:.0f}s")
    if not sc.ready:
        fails.append(f"{lesson.id}: reset failed: {sc.detail}")
    return fails


async def main(ids: list[str]) -> int:
    settings = Settings()
    cluster = Cluster(settings)
    lab = SimpleNamespace(settings=settings, cluster=cluster)
    registry = Registry(settings.plugins_dir)
    registry.load()
    sc = Scenario(lab, settings.plugins_dir / "scenarios" / "kestrel")
    await sc.start()
    while not sc.ready and "failed" not in sc.detail:
        await asyncio.sleep(2)
    if not sc.ready:
        print("scenario didn't start:", sc.detail)
        return 1
    lessons = [l for l in registry.lessons.values() if l.kind in ("incident", "experiment")]
    if ids:
        lessons = [l for l in lessons if l.id in ids]
    fails: list[str] = []
    for lesson in lessons:
        fails += await run_one(sc, lesson)
    print()
    for f in fails:
        print("FAIL", f)
    print(f"{len(lessons)} drills, {len(fails)} failures")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
