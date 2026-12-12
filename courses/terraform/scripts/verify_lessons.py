#!/usr/bin/env python3
"""Lesson suite: drive every gradable lesson through the real API.

For each config/task lesson:
  1. starter:  set the lesson up fresh, Run with the starter files, Check: at least one check must fail.
  2. solution: set it up fresh, Run with the solution files, run commands.sh in the console, Check:
               every check must pass.
  3. mistakes: for each folder in mistakes/ (files that replace the starter, and an optional
               commands.sh), every check listed in its `expect.yaml` (`fail: [ids]`, `message: regex`)
               must fail, and the rest of the lesson must still grade.
     alternatives: each folder in alternatives/ must pass every check.

Usage:
    python scripts/verify_lessons.py --base http://localhost:8000 [lesson-id ...] [--json report.json]
        [--mistakes] [--skip-starter] [--account NAME]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))
from tf_lab.lessons import Registry, read_tree  # noqa: E402


class Client:
    def __init__(self, base: str, account: str | None = None):
        self.http = httpx.Client(base_url=base, timeout=60)
        if account:  # accounts mode: one workspace per account, so suites can run side by side
            creds = {"username": account, "password": f"{account}-verify-pass"}
            r = self.http.post("/api/auth/signup", json=creds)
            if r.status_code == 409:
                r = self.http.post("/api/auth/login", json=creds)
            r.raise_for_status()

    def job(self, j: dict, timeout: float = 600) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            s = self.http.get(f"/api/jobs/{j['id']}").json()
            if s["status"] in ("done", "error"):
                return s
            time.sleep(0.7)
        raise TimeoutError(f"job {j['id']} ({j['title']}) did not finish")

    def post(self, path: str, body: dict | None = None) -> dict:
        r = self.http.post(path, json=body or {})
        if r.status_code >= 400:
            raise RuntimeError(f"{path}: HTTP {r.status_code} {r.text[:300]}")
        return r.json()

    def setup(self, lid: str) -> dict:
        s = self.job(self.post(f"/api/lessons/{lid}/setup", {"fresh": True}))
        if s["status"] != "done":
            raise RuntimeError("setup failed:\n" + "\n".join(l["text"] for l in s["output"][-30:]))
        return s

    def run(self, lid: str, files: dict[str, str], starter: dict[str, str] | None = None) -> dict:
        # Delete only starter files the submission drops; files that setup
        # created (state, lock files, kubeconfigs) stay, as they would for a learner.
        delete = sorted(set(starter or {}) - set(files))
        return self.job(self.post(f"/api/lessons/{lid}/run", {"files": files, "delete": delete}))

    def save(self, lid: str, files: dict[str, str]) -> None:
        """Write files without running anything (task lessons edit, then use the console)."""
        r = self.http.put(f"/api/lessons/{lid}/files", json={"files": files, "delete": []})
        r.raise_for_status()

    def command(self, lid: str, line: str) -> dict:
        return self.job(self.post(f"/api/lessons/{lid}/command", {"line": line}))

    def check(self, lid: str) -> list[dict]:
        return self.job(self.post(f"/api/lessons/{lid}/check"))["checks"]


def tail(job: dict, n: int = 12) -> str:
    return "\n".join("    " + l["text"] for l in job.get("output", [])[-n:])


def attempt(c: Client, lesson, files: dict[str, str] | None, commands: list[str], log) -> list[dict]:
    lid = lesson.id
    c.setup(lid)
    if lesson.kind == "config" and files is not None:
        r = c.run(lid, files, lesson.starter_files())
        log(f"  run exit {r['exit_code']}")
    elif files:
        c.save(lid, files)
        log(f"  saved {', '.join(sorted(files))}")
    for line in commands:
        r = c.command(lid, line)
        log(f"  $ {line[:100]} -> {r['exit_code']}")
        if r["exit_code"] not in (0, 2) and not line.rstrip().endswith("|| true"):
            log(tail(r))
    return c.check(lid)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--account", help="sign up or log in as this user (server in accounts mode)")
    ap.add_argument("--skip-starter", action="store_true")
    ap.add_argument("--mistakes", action="store_true", help="also grade mistakes/ and alternatives/")
    ap.add_argument("lessons", nargs="*")
    args = ap.parse_args()
    reg = Registry(ROOT / "plugins")
    reg.load()
    c = Client(args.base, args.account)
    targets = [l for l in reg.ordered() if l.kind in ("config", "task") and (not args.lessons or l.id in args.lessons or l.pack in args.lessons)]
    report, failed = [], 0

    def log(msg: str) -> None:
        print(msg, flush=True)

    for lesson in targets:
        row = {"lesson": lesson.id, "kind": lesson.kind}
        log(f"== {lesson.id}")
        t0 = time.time()
        try:
            if not args.skip_starter:
                checks = attempt(c, lesson, lesson.starter_files() if lesson.kind == "config" else None, [], log)
                fails = [x for x in checks if x["status"] != "pass"]
                row["starter"] = "PASS" if fails else "FAIL"
                log(f"  starter: {len(fails)}/{len(checks)} checks fail -> {row['starter']}")
                if not fails:
                    failed += 1
            sol = lesson.solution_files()
            if lesson.kind != "config":  # only the files the solution changes
                start = lesson.starter_files()
                sol = {k: v for k, v in sol.items() if start.get(k) != v}
            checks = attempt(c, lesson, sol, lesson.solution_commands(), log)
            bad = [x for x in checks if x["status"] != "pass"]
            row["solution"] = "PASS" if not bad and checks else "FAIL"
            for x in bad:
                log(f"  x {x['id']}: {x['detail']}")
            log(f"  solution: {len(checks) - len(bad)}/{len(checks)} pass -> {row['solution']}")
            if bad or not checks:
                failed += 1
            if args.mistakes:
                for kind in ("mistakes", "alternatives"):
                    for d in sorted((lesson.path / kind).glob("*/")) if (lesson.path / kind).exists() else []:
                        files = lesson.starter_files() | {k: v for k, v in read_tree(d).items() if k not in ("expect.yaml", "commands.sh")}
                        if (d / "solution.tf").exists():
                            files.pop("solution.tf", None)
                            files[lesson.main_file] = (d / "solution.tf").read_text()
                        cmds = [l for l in (d / "commands.sh").read_text().splitlines() if l.strip() and not l.startswith("#")] if (d / "commands.sh").exists() else (lesson.solution_commands() if kind == "alternatives" else [])
                        exp = yaml.safe_load((d / "expect.yaml").read_text()) if (d / "expect.yaml").exists() else {}
                        if exp.get("commands") is not None:
                            cmds = exp["commands"]
                        if lesson.kind != "config":  # task lessons: save only what the case changes
                            start = lesson.starter_files()
                            files = {k: v for k, v in files.items() if start.get(k) != v}
                        res = attempt(c, lesson, files, cmds, log)
                        by = {x["id"]: x for x in res}
                        if kind == "alternatives":
                            ok = all(x["status"] == "pass" for x in res)
                            for x in res:
                                if x["status"] != "pass":
                                    log(f"    x {x['id']}: {x['detail'][:200]}")
                        else:
                            want = exp.get("fail") or []
                            ok = bool(want) and all(by.get(i, {}).get("status") == "fail" for i in want)
                            import re
                            if ok and exp.get("message"):
                                ok = any(re.search(exp["message"], by[i]["detail"], re.I) for i in want)
                            for i in want:
                                log(f"    {i}: {by.get(i, {}).get('status')} {by.get(i, {}).get('detail', '')[:160]}")
                        row.setdefault(kind, {})[d.name] = "PASS" if ok else "FAIL"
                        log(f"  {kind[:-1]} {d.name}: {'PASS' if ok else 'FAIL'}")
                        if not ok:
                            failed += 1
        except Exception as e:
            row["error"] = str(e)
            log(f"  ERROR {e}")
            failed += 1
        row["seconds"] = round(time.time() - t0)
        report.append(row)
    if args.json:
        args.json.write_text(json.dumps(report, indent=1))
    log(f"\n{len(targets)} lessons, {failed} failures")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
