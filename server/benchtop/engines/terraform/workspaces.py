"""Workspaces: one directory and one ServiceAccount per learner.

``/workspaces/<ws>/`` holds the Terraform root module the learner is working on; one lesson
is set up in it at a time. Setting up a lesson resets it: the workspace's namespaces
(``<ws>-*``) and CRDs are deleted, the directory is emptied, and the lesson's starting point is
built (setup files, setup commands run as the workspace, lab steps run as admin, then the
starter files or the learner's saved draft).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import time
from pathlib import Path
from typing import AsyncIterator

from .cluster import Cluster
from .jobs import Job
from .lessons import Lesson, expand, read_tree
from .runner import Runner

log = logging.getLogger("benchtop.terraform.workspaces")

MAX_FILES = 200
MAX_TOTAL = 2 * 1024 * 1024
PATH_RE = re.compile(r"^(?!/)(?!.*\.\.)[A-Za-z0-9_.\-/]+$")
HIDDEN = {".lab", ".home", ".terraform"}


def ws_for(user_id: str | None, default: str) -> str:
    if not user_id:
        return default
    return "u" + hashlib.sha256(user_id.encode()).hexdigest()[:5]


class Workspaces:
    def __init__(self, settings, runner: Runner, cluster: Cluster):
        self.settings = settings
        self.runner = runner
        self.cluster = cluster
        self.root: Path = settings.workspaces_dir
        self.root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------- paths and env

    def dir(self, ws: str) -> Path:
        return self.root / ws

    def lab_dir(self, ws: str) -> Path:
        return self.dir(ws) / ".lab"

    def values(self, ws: str) -> dict[str, str]:
        # Route hosts follow OpenShift's default, <route>-<namespace>.<apps domain>, which the
        # router's wildcard certificate covers; namespaces start with the workspace id.
        return {"ws": ws, "apps": self.settings.apps_domain}

    def env(self, ws: str, extra: dict[str, str] | None = None) -> dict[str, str]:
        d = self.dir(ws)
        kube = str(d / ".lab" / "kubeconfig")
        return {
            "TF_CLI_CONFIG_FILE": self.settings.terraformrc,
            "TF_IN_AUTOMATION": "1",
            "TF_INPUT": "0",
            "CHECKPOINT_DISABLE": "1",
            "KUBECONFIG": kube,
            "KUBE_CONFIG_PATH": kube,
            "WS": ws,
            "APPS_DOMAIN": self.settings.apps_domain,
            "TF_VAR_ws": ws,
            "HOME": str(d / ".home"),
        } | (extra or {})

    # ------------------------------------------------------------- state file

    def state(self, ws: str) -> dict:
        p = self.lab_dir(ws) / "state.json"
        try:
            return json.loads(p.read_text())
        except (OSError, ValueError):
            return {}

    def save_state(self, ws: str, data: dict) -> None:
        self.lab_dir(ws).mkdir(parents=True, exist_ok=True)
        (self.lab_dir(ws) / "state.json").write_text(json.dumps(data, indent=1))

    def history(self, ws: str) -> list[dict]:
        return self.state(ws).get("console", [])

    def record(self, ws: str, entry: dict) -> None:
        st = self.state(ws)
        hist = st.setdefault("console", [])
        hist.append(entry)
        del hist[:-200]
        self.save_state(ws, st)

    # ------------------------------------------------------------- files

    def files(self, ws: str) -> list[dict]:
        d = self.dir(ws)
        out = []
        for rel, text in read_tree(d).items():
            if set(Path(rel).parts) & HIDDEN:
                continue
            out.append({"path": rel, "content": text, "size": len(text)})
        return out

    def write_files(self, ws: str, files: dict[str, str], delete: list[str] | None = None) -> None:
        if len(files) > MAX_FILES or sum(len(v) for v in files.values()) > MAX_TOTAL:
            raise ValueError("too many files or too much text")
        d = self.dir(ws)
        for rel in delete or []:
            p = self._safe(d, rel)
            if p.is_file():
                p.unlink()
        for rel, text in files.items():
            p = self._safe(d, rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)

    @staticmethod
    def _safe(base: Path, rel: str) -> Path:
        if not PATH_RE.match(rel) or set(Path(rel).parts) & HIDDEN:
            raise ValueError(f"bad file path {rel!r}")
        p = (base / rel).resolve()
        if base.resolve() not in p.parents:
            raise ValueError(f"bad file path {rel!r}")
        return p

    # ------------------------------------------------------------- lifecycle

    async def ensure(self, ws: str) -> None:
        """Directory, ServiceAccount and kubeconfig exist."""
        d = self.dir(ws)
        (d / ".lab").mkdir(parents=True, exist_ok=True)
        (d / ".home").mkdir(parents=True, exist_ok=True)
        kube = d / ".lab" / "kubeconfig"
        fresh = kube.exists() and time.time() - kube.stat().st_mtime < 12 * 3600
        if not fresh:
            await self.cluster.ensure_workspace_sa(ws)
            kube.write_text(await self.cluster.kubeconfig(f"ws-{ws}", context_ns=f"{ws}-default"))
            kube.chmod(0o600)

    async def wipe(self, ws: str, job: Job | None = None) -> None:
        say = job.line if job else (lambda *_: None)
        gone = await self.cluster.delete_namespaces(f"{ws}-")
        await self.cluster.delete_cluster_scoped(ws)
        if gone:
            say(f"Deleted namespaces: {', '.join(gone)}")
        try:
            if freed := await self.cluster.recycle_volumes():
                say(f"Emptied and freed volumes: {', '.join(freed)}")
        except Exception as e:  # a stuck volume shouldn't block setting up a lesson
            log.warning("volume recycle failed: %s", e)
        d = self.dir(ws)
        keep = d / ".lab" / "kubeconfig"
        saved = keep.read_text() if keep.exists() else None
        hist = self.history(ws)
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
        (d / ".lab").mkdir(parents=True, exist_ok=True)
        if saved:
            keep.write_text(saved)
            keep.chmod(0o600)
        self.save_state(ws, {"console": hist[-50:]})

    async def stream(self, ws: str, command: str, job: Job, *, timeout: float | None = None, echo: bool = True, cwd: str = "") -> int:
        """Run a command as the workspace, streaming into the job. Returns the exit code."""
        if echo:
            job.line(f"$ {command}", "command")
        code = -1
        async for ev in self.runner.stream(ws, command, self.env(ws), cwd=cwd, timeout=timeout):
            if ev["type"] == "output":
                job.line(ev["text"], ev["stream"])
            elif ev["type"] == "exit":
                code = ev["code"]
        return code

    async def setup(self, ws: str, lesson: Lesson, job: Job, files: dict[str, str] | None = None) -> None:
        """Reset the workspace and build the lesson's starting point."""
        values = self.values(ws)
        job.line(f"Setting up {lesson.title} in workspace {ws}")
        await self.wipe(ws, job)
        await self.ensure(ws)
        d = self.dir(ws)
        setup = lesson.setup
        setup_dir = lesson.path / str(setup.get("files", "setup"))
        staged = read_tree(setup_dir)
        if staged:
            self.write_files(ws, {k: expand(v, values) if k.endswith((".tfvars", ".sh")) else v for k, v in staged.items()})
        for step in _steps(setup.get("run")):
            code = await self.stream(ws, expand(step, values), job, timeout=lesson.runtime.get("setup_timeout", 240))
            if code != 0:
                raise RuntimeError(f"setup step failed (exit {code}): {step.splitlines()[0][:120]}")
        for step in _steps(setup.get("lab")):
            cmd = expand(step, values | {"dir": str(d)})
            job.line(f"lab $ {cmd.splitlines()[0][:200]}", "command")
            code, out = await self.cluster.shell(f"cd {_q(str(d))} && {cmd}", timeout=120)
            for l in out.splitlines()[-40:]:
                job.line(l, "stdout")
            if code != 0:
                raise RuntimeError(f"lab setup step failed (exit {code})")
        if setup.get("clean", False):
            for rel in staged:
                p = d / rel
                if p.is_file():
                    p.unlink()
        start = files if files is not None else lesson.starter_files()
        if start:
            self.write_files(ws, start)
        remembered = {}
        for r in setup.get("remember") or []:
            r = expand(r, values)
            obj = await self.cluster.get(r["kind"], r["name"], r.get("namespace"))
            if obj:
                remembered[f"{r['kind']}/{r.get('namespace', '')}/{r['name']}"] = obj["metadata"]["uid"]
        st = self.state(ws)
        st.update({"lesson": lesson.id, "set_up_at": time.time(), "remembered": remembered})
        self.save_state(ws, st)
        job.line("Ready.")

    def lesson_ready(self, ws: str, lesson_id: str) -> bool:
        return self.state(ws).get("lesson") == lesson_id


def _steps(spec) -> list[str]:
    if not spec:
        return []
    if isinstance(spec, str):
        return [spec.strip()] if spec.strip() else []
    return [str(s).strip() for s in spec if str(s).strip()]


def _q(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"
