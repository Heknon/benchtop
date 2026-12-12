"""The Terraform engine: real Terraform against a real OpenShift cluster, per workspace.

Each learner gets a workspace: a directory the runner executes in, plus the cluster
projects named ``<ws>-*`` and a ServiceAccount that can touch nothing else. A lesson
is set up in the workspace (starter files, optional setup commands), the learner
edits files, runs the lesson's command or anything in the console, and **Check**
grades a fresh plan, the state, the cluster objects, HTTP through the router and
hidden ``terraform test`` variants (``grader.py``).

Work runs as jobs (setup, run, console, check) that stream their output over SSE.
The incident and experiment lessons share the kestrel platform (``scenario.py``):
a Terraform repository applied by a simulated CI, which faults break.

Settings come from ``BENCHTOP_TERRAFORM_*``. Locally the cluster is MicroShift
(compose); on OpenShift it is the cluster Benchtop runs on (Helm chart).
Routes specific to this engine live under ``/api/courses/<course>/``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ...config import env, env_bool, env_list
from ..base import Engine
from . import grader, quiz
from .cluster import Cluster
from .drills import Drills
from .jobs import Job, Jobs
from .lessons import Registry, expand
from .runner import Runner
from .workspaces import Workspaces, ws_for

log = logging.getLogger("benchtop.terraform")


@dataclass
class TerraformSettings:
    """``BENCHTOP_TERRAFORM_*``. Field names match what the engine's modules read."""

    # Where workspaces live. The API writes files here; the runner executes in it.
    workspaces_dir: Path = field(default_factory=lambda: Path(env("BENCHTOP_TERRAFORM_WORKSPACES", "/workspaces")))
    # Empty: run commands in-process (development). Otherwise the terraform-runner URL.
    runner_url: str = field(default_factory=lambda: env("BENCHTOP_TERRAFORM_RUNNER_URL"))
    run_timeout: float = field(default_factory=lambda: float(env("BENCHTOP_TERRAFORM_RUN_TIMEOUT", "120")))
    # Terraform CLI config (a filesystem provider mirror: no registry access needed).
    terraformrc: str = field(default_factory=lambda: env("BENCHTOP_TERRAFORM_TERRAFORMRC", "/etc/benchtop/terraformrc"))
    tool_path: str = field(default_factory=lambda: env("BENCHTOP_TERRAFORM_TOOL_PATH"))
    # The cluster: an admin kubeconfig for setup, reads and faults; learners get a
    # per-workspace ServiceAccount token.
    admin_kubeconfig: str = field(default_factory=lambda: env("BENCHTOP_TERRAFORM_ADMIN_KUBECONFIG", "/etc/benchtop/terraform/admin.kubeconfig"))
    api_server: str = field(default_factory=lambda: env("BENCHTOP_TERRAFORM_API_SERVER", "https://microshift:6443"))
    router_url: str = field(default_factory=lambda: env("BENCHTOP_TERRAFORM_ROUTER_URL", "http://microshift"))
    # The name to verify the API certificate against when api_server names a host the
    # certificate doesn't (MicroShift reached by a bridge address). Empty: don't override.
    tls_server_name: str = field(default_factory=lambda: env("BENCHTOP_TERRAFORM_TLS_SERVER_NAME", "microshift"))
    apps_domain: str = field(default_factory=lambda: env("BENCHTOP_TERRAFORM_APPS_DOMAIN", "apps.lab"))
    # Workspace id when nobody signs in (open mode).
    default_ws: str = field(default_factory=lambda: env("BENCHTOP_TERRAFORM_DEFAULT_WS", "lab1"))
    bootstrap: bool = field(default_factory=lambda: env_bool("BENCHTOP_TERRAFORM_BOOTSTRAP", True))
    scenario_enabled: bool = field(default_factory=lambda: env_bool("BENCHTOP_TERRAFORM_SCENARIO", True))
    # The kestrel repository and CI checkout. It applies as admin, so it must not be
    # under workspaces_dir, which the runner (and so every learner) can read.
    scenario_dir: str = field(default_factory=lambda: env("BENCHTOP_TERRAFORM_SCENARIO_DIR", "/var/lib/benchtop/terraform-scenario"))
    lesson_packs: list[str] = field(default_factory=lambda: env_list("BENCHTOP_TERRAFORM_PACKS"))
    reload: bool = False
    fault_ttl_s: int = 900


class FilesBody(BaseModel):
    files: dict[str, str] = {}
    delete: list[str] = []


class RunBody(BaseModel):
    files: dict[str, str] | None = None
    delete: list[str] = []
    command: str | None = None  # a quick command instead of the lesson's run command


class CommandBody(BaseModel):
    line: str


class TerraformEngine(Engine):
    name = "terraform"
    run_kinds = ()  # runs go through jobs, not POST /api/runs
    code_kinds = ("config",)  # the workbench runs terraform and oc for config lessons

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        s = TerraformSettings()
        s.reload = self.settings.reload
        s.fault_ttl_s = self.settings.fault_ttl_s
        self.tf = s
        self.registry = Registry(self.course.path, s.lesson_packs)
        self.registry.load()
        self.runner = Runner(s)
        self.cluster = Cluster(s)
        self.cluster.bootstrap_file = self.course.path / "deploy" / "cluster" / "bootstrap.yaml"
        self.workspaces = Workspaces(s, self.runner, self.cluster)
        self.jobs = Jobs()
        self.scenario = None
        self._drills: Drills | None = None
        self.bootstrapped: str | None = None
        self._health: dict[str, Any] = {"t": 0.0, "v": None}

    @property
    def drills(self):
        return self._drills

    # ------------------------------------------------------------ lifecycle
    async def startup(self) -> None:
        if self.settings.environment == "unit":
            return
        if self.tf.bootstrap:
            try:
                await self.cluster.bootstrap()
                self.bootstrapped = "ok"
            except Exception as e:  # the course still loads; health shows why
                self.bootstrapped = f"failed: {e}"
                log.error("cluster bootstrap failed: %s", e)
        kestrel = self.course.path / "scenarios" / "kestrel"
        if self.tf.scenario_enabled and kestrel.exists():
            from .scenario import Scenario

            self.scenario = Scenario(_LabView(self), kestrel)
            self._drills = Drills(self.scenario.apply, self.scenario.load, self.scenario.reset, self.scenario.query)
            try:
                await self.scenario.start()
            except Exception as e:  # no cluster yet: lessons still load, incidents report it
                log.error("kestrel scenario failed to start: %s", e)

    # ------------------------------------------------------------ helpers
    def lesson(self, lesson_id: str):
        if self.tf.reload:
            self.registry.maybe_reload()
        lesson = self.registry.get(lesson_id)
        if lesson is None:
            raise HTTPException(404, f"No lesson {lesson_id}")
        return lesson

    def ws_of(self, request: Request) -> str:
        user = getattr(request.state, "user", None)
        per_user = user is not None and self.app.state.auth_mode != "open"
        return ws_for(user.id if per_user else None, self.tf.default_ws)

    async def _draft(self, request: Request, lesson_id: str) -> dict[str, str] | None:
        user = getattr(request.state, "user", None)
        if not user:
            return None
        raw = await self.db.get_draft(user.id, lesson_id)
        try:
            data = json.loads(raw) if raw else None
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    async def _save_draft(self, request: Request, lesson_id: str, files: dict[str, str]) -> None:
        user = getattr(request.state, "user", None)
        if user:
            await self.db.put_draft(user.id, lesson_id, json.dumps(files))

    def _workspace_files(self, ws: str) -> dict[str, str]:
        return {f["path"]: f["content"] for f in self.workspaces.files(ws) if not f["path"].startswith("terraform.tfstate")}

    def _require_ready(self, ws: str, lesson) -> None:
        if not self.workspaces.lesson_ready(ws, lesson.id):
            raise HTTPException(409, "Set this lesson up first: the workspace holds another lesson.")

    async def grade(self, ws: str, lesson, job: Job | None = None) -> list[dict]:
        if job:
            job.set(status="grading")
        checks, observed = await grader.evaluate(_LabView(self), ws, lesson, job)
        if job:
            job.set(checks=checks, observed=observed)
        return checks

    async def live_value(self, ws: str, q: dict) -> tuple[bool, str]:
        spec = q.get("live") or {}
        code, out, err = await self.runner.run(ws, expand(spec["command"], self.workspaces.values(ws)), self.workspaces.env(ws), timeout=60)
        if code != 0:
            return False, f"Could not read the live value: {grader.first_error(err or out)}"
        value = out.strip()
        if spec.get("regex"):
            m = re.search(spec["regex"], value, re.M)
            if not m:
                return False, "The workspace doesn't show that value yet."
            value = m.group(1) if m.groups() else m.group(0)
        return True, value

    # ------------------------------------------------------------ what the UI is told
    def meta(self) -> dict:
        return {
            "engine": self.name, "backends": [], "scenario": self.scenario.public() if self.scenario else None,
            "capabilities": [], "runs_enabled": self.settings.runs_enabled, "runner": self.runner.mode,
            "apps_domain": self.tf.apps_domain, "bootstrap": self.bootstrapped, "plugin_errors": self.registry.errors,
        }

    async def health(self) -> dict:
        if time.time() - self._health["t"] < 5 and self._health["v"]:
            return self._health["v"]
        (c_ok, c_detail), (r_ok, r_detail) = await asyncio.gather(self.cluster.healthy(), self.runner.healthy())
        v: dict[str, Any] = {"cluster": {"ok": c_ok, "detail": c_detail}, "runner": {"ok": r_ok, "detail": r_detail, "mode": self.runner.mode}}
        if self.scenario:
            v["scenario"] = self.scenario.health()
        self._health.update(t=time.time(), v=v)
        return v

    async def runner_health(self) -> dict:
        ok, detail = await self.runner.healthy()
        return {"ok": ok, "detail": detail, "mode": self.runner.mode}

    def active_for(self, user_id: str) -> bool:
        return False

    # ------------------------------------------------------------ shared lesson routes
    async def lesson_view(self, lesson, request: Request) -> dict:
        tl = self.lesson(lesson.id)
        out = tl.public()
        # The fields every engine's lessons carry, so the shared lesson views work.
        out.setdefault("tools", [])
        out.setdefault("env", {})
        saved = await self._draft(request, tl.id)
        if saved:
            out["draft"] = [{"path": k, "content": v} for k, v in saved.items()]
        # Placeholders the learner sees in prose: their own workspace id and apps domain.
        values = self.workspaces.values(self.ws_of(request))
        out["body"] = expand(out["body"], values)
        out["hints"] = expand(out["hints"], values)
        if out.get("quiz"):
            out["quiz"] = expand(out["quiz"], values)
        out["checks"] = expand(out["checks"], values)
        return out

    async def answer(self, lesson, req, request: Request) -> dict:
        tl = self.lesson(lesson.id)
        ws = self.ws_of(request)
        activity = self._drills.last.get(tl.id) if self._drills else None

        async def live(q: dict):
            return await self.live_value(ws, q)

        async def evidence(q: dict, command: str):
            if not self.scenario:
                return False, "The incident scenario isn't running."
            return await self.scenario.evidence(q, command)

        try:
            out = await quiz.grade(tl, req.question, req.answer, activity=activity, live=live, evidence=evidence)
        except KeyError:
            raise HTTPException(404, "Unknown question")
        if out.get("correct") and self._drills and tl.kind in ("experiment", "incident"):
            self._drills.record(tl.id, request.state.user.display_name, req.question)
        return out

    async def setup_lesson(self, lesson, request: Request) -> dict:
        """Prepare the learner's workspace for this lesson (a job)."""
        tl = self.lesson(lesson.id)
        ws = self.ws_of(request)
        try:
            body = await request.json()
        except ValueError:
            body = {}
        fresh = bool((body or {}).get("fresh"))
        files = None if fresh else await self._draft(request, tl.id)
        if fresh:
            await self._save_draft(request, tl.id, tl.starter_files())

        async def work(job: Job) -> None:
            await self.workspaces.setup(ws, tl, job, files)

        return self.jobs.start(ws, tl.id, "setup", f"Set up {tl.title}", work).summary()

    async def start_activity(self, lesson, user) -> dict:
        tl = self.lesson(lesson.id)
        if not self._drills or tl.kind not in ("experiment", "incident"):
            raise HTTPException(400, "This lesson has nothing to start.")
        try:
            act = self._drills.start(tl.kind, tl.id, tl.title, user.display_name, tl.meta.get(tl.kind) or {})
        except RuntimeError as e:
            raise HTTPException(409, str(e))
        return {"activity": act.public()}

    async def scenario_state(self) -> dict:
        if not self.scenario:
            raise HTTPException(404, "The kestrel platform isn't running.")
        return self.scenario.status()

    async def set_chaos(self, service_id: str, req) -> dict:
        raise HTTPException(404, "This course's faults come from its incidents, not from service sliders.")

    async def set_load(self, req) -> dict:
        raise HTTPException(404, "This course has no load generator.")

    async def reset_scenario(self) -> dict:
        if not self.scenario:
            raise HTTPException(404, "The kestrel platform isn't running.")
        if self._drills and self._drills.busy():
            raise HTTPException(409, "An incident or experiment is running; stop it first.")
        asyncio.create_task(self.scenario.reset())
        return {"ok": True}

    def gameday(self) -> dict:
        d = self._drills
        act = d.current if d else None
        tl = self.registry.get(act.lesson) if act else None
        qs = ((tl.meta.get("quiz") or {}).get("questions") or []) if tl else []
        return {"course": self.course.id, "activity": act.public(reveal=True) if act else None,
                "questions": [{"id": q.get("id", f"q{i}"), "prompt": q.get("prompt", "")} for i, q in enumerate(qs)],
                "board": d.board(act.lesson) if act else {}}

    # ------------------------------------------------------------ engine routes
    def install(self) -> None:  # noqa: C901
        app, cid = self.app, self.course.id
        base = f"/api/courses/{cid}"

        @app.get(f"{base}/lessons/{{pack}}/{{slug}}/workspace")
        async def workspace(pack: str, slug: str, request: Request) -> dict:
            tl = self.lesson(f"{pack}/{slug}")
            ws = self.ws_of(request)
            st = self.workspaces.state(ws)
            ready = st.get("lesson") == tl.id
            last = self.jobs.last_run(ws, tl.id)
            return {
                "ws": ws, "ready": ready, "current": st.get("lesson"), "busy": self.jobs.busy(ws),
                "files": self.workspaces.files(ws) if ready else [],
                "history": [h for h in self.workspaces.history(ws) if h.get("t", 0) >= st.get("set_up_at", 0)][-50:] if ready else [],
                "last_run": last.summary() if last else None,
            }

        @app.put(f"{base}/lessons/{{pack}}/{{slug}}/files")
        async def put_files(pack: str, slug: str, body: FilesBody, request: Request) -> dict:
            tl = self.lesson(f"{pack}/{slug}")
            ws = self.ws_of(request)
            self._require_ready(ws, tl)
            try:
                self.workspaces.write_files(ws, body.files, body.delete)
            except ValueError as e:
                raise HTTPException(400, str(e))
            await self._save_draft(request, tl.id, self._workspace_files(ws))
            return {"ok": True}

        @app.post(f"{base}/lessons/{{pack}}/{{slug}}/run")
        async def run(pack: str, slug: str, body: RunBody, request: Request) -> dict:
            if not self.settings.runs_enabled:
                raise HTTPException(403, "Code execution is disabled on this deployment.")
            tl = self.lesson(f"{pack}/{slug}")
            ws = self.ws_of(request)
            self._require_ready(ws, tl)
            if body.files is not None:
                try:
                    self.workspaces.write_files(ws, body.files, body.delete)
                except ValueError as e:
                    raise HTTPException(400, str(e))
                await self._save_draft(request, tl.id, self._workspace_files(ws))
            command = body.command or tl.run_command
            quick = body.command is not None

            async def work(job: Job) -> None:
                code = await self.workspaces.stream(ws, command, job, timeout=tl.runtime.get("timeout"))
                job.set(exit_code=code)
                self.workspaces.record(ws, {"line": command, "code": code, "output": "\n".join(l["text"] for l in job.output[-80:])[-4000:], "t": time.time()})
                if not quick:
                    await self.grade(ws, tl, job)

            return self.jobs.start(ws, tl.id, "command" if quick else "run", command[:80], work).summary()

        @app.post(f"{base}/lessons/{{pack}}/{{slug}}/command")
        async def command(pack: str, slug: str, body: CommandBody, request: Request) -> dict:
            if not self.settings.runs_enabled:
                raise HTTPException(403, "Code execution is disabled on this deployment.")
            tl = self.lesson(f"{pack}/{slug}")
            ws = self.ws_of(request)
            self._require_ready(ws, tl)
            line = body.line.strip()
            if not line:
                raise HTTPException(400, "Empty command")

            async def work(job: Job) -> None:
                started = time.time()
                code = await self.workspaces.stream(ws, line, job, timeout=tl.runtime.get("timeout"), echo=False)
                job.set(exit_code=code)
                out = "\n".join(l["text"] for l in job.output if l["stream"] in ("stdout", "stderr"))
                self.workspaces.record(ws, {"line": line, "code": code, "output": out[-4000:], "t": started, "duration_ms": round((time.time() - started) * 1000)})

            return self.jobs.start(ws, tl.id, "console", line[:80], work).summary()

        @app.post(f"{base}/lessons/{{pack}}/{{slug}}/check")
        async def check(pack: str, slug: str, request: Request) -> dict:
            tl = self.lesson(f"{pack}/{slug}")
            ws = self.ws_of(request)
            self._require_ready(ws, tl)

            async def work(job: Job) -> None:
                await self.grade(ws, tl, job)

            return self.jobs.start(ws, tl.id, "check", "Check", work).summary()

        @app.get(f"{base}/lessons/{{pack}}/{{slug}}/inspect")
        async def inspect(pack: str, slug: str, request: Request) -> dict:
            """What the inspector shows: resources in state and objects in the workspace's projects."""
            tl = self.lesson(f"{pack}/{slug}")
            ws = self.ws_of(request)
            out: dict[str, Any] = {"state": [], "objects": [], "namespaces": []}
            if not self.workspaces.lesson_ready(ws, tl.id):
                return out
            if not self.jobs.busy(ws):
                await self.runner.run(ws, "mkdir -p .lab && (test -d .terraform && terraform show -json -no-color 2>/dev/null || echo '{}') > .lab/inspect.json", self.workspaces.env(ws), timeout=60)
                try:
                    js = (self.workspaces.dir(ws) / ".lab" / "inspect.json").read_text()
                    data = json.loads(js) if js.strip().startswith("{") else {}
                    out["state"] = [{"address": r["address"], "type": r["type"], "id": (r.get("values") or {}).get("id")}
                                    for r in grader.state_resources((data.get("values") or {}).get("root_module"))]
                except (OSError, ValueError):
                    pass
            try:
                nss = await self.cluster.namespaces(f"{ws}-")
                out["namespaces"] = [n["metadata"]["name"] for n in nss]
                for ns in out["namespaces"][:8]:
                    items = await self.cluster.list("deployments,services,routes,configmaps,secrets,pods,persistentvolumeclaims,horizontalpodautoscalers,networkpolicies,resourcequotas", ns)
                    for o in items:
                        if o["kind"] == "ConfigMap" and o["metadata"]["name"] in ("kube-root-ca.crt", "openshift-service-ca.crt"):
                            continue
                        if o["kind"] == "Secret" and o.get("type", "").startswith("kubernetes.io/"):
                            continue
                        out["objects"].append({"kind": o["kind"], "namespace": ns, "name": o["metadata"]["name"], "status": _status(o), "manager": _manager(o)})
            except Exception as e:
                out["error"] = str(e)[:200]
            return out

        def own_job(job_id: str, request: Request) -> Job:
            job = self.jobs.get(job_id)
            if not job or (job.ws != self.ws_of(request) and getattr(request.state.user, "role", "") != "admin"):
                raise HTTPException(404, "No such job")
            return job

        @app.get(f"{base}/jobs/{{job_id}}")
        async def get_job(job_id: str, request: Request) -> dict:
            return own_job(job_id, request).snapshot()

        @app.get(f"{base}/jobs/{{job_id}}/events")
        async def job_events(job_id: str, request: Request):
            job = own_job(job_id, request)
            q: asyncio.Queue = asyncio.Queue()

            async def stream():
                job.subscribers.append(q)
                try:
                    yield _sse("snapshot", job.snapshot())
                    if job.status in ("done", "error"):
                        yield _sse("end", job.summary())
                        return
                    while True:
                        try:
                            event, data = await asyncio.wait_for(q.get(), timeout=15)
                        except asyncio.TimeoutError:
                            yield ": keep-alive\n\n"
                            continue
                        yield _sse(event, data)
                        if event == "end":
                            return
                finally:
                    if q in job.subscribers:
                        job.subscribers.remove(q)

            return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

        @app.post(f"{base}/scenario/console")
        async def scenario_console(body: CommandBody) -> dict:
            if not self.scenario:
                raise HTTPException(404, "The kestrel platform isn't running.")
            return await self.scenario.console(body.line.strip())

        @app.get(f"{base}/stack")
        async def stack(request: Request) -> dict:
            try:
                version = await self.cluster.version()
            except Exception as e:
                version = {"error": str(e)[:200]}
            return {
                "cluster": version, "router": self.tf.router_url, "api_server": self.tf.api_server, "runner": self.runner.mode,
                "ws": self.ws_of(request), "apps_domain": self.tf.apps_domain,
                "check_types": sorted(set(grader.CHECKS) | grader.DEFERRED), "errors": self.registry.errors,
                "scenario": self.scenario.public() if self.scenario else None,
            }


class _LabView:
    """What grader.py and scenario.py call ``lab``: the engine with the Terraform settings."""

    def __init__(self, engine: TerraformEngine):
        self._e = engine
        self.settings = engine.tf

    def __getattr__(self, name: str):
        return getattr(self._e, name)


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _status(o: dict) -> str:
    k, st, spec = o["kind"], o.get("status") or {}, o.get("spec") or {}
    if k == "Deployment":
        return f"{st.get('availableReplicas', 0)}/{spec.get('replicas', 0)} available"
    if k == "Pod":
        return st.get("phase", "")
    if k == "Route":
        ing = (st.get("ingress") or [{}])[0]
        adm = next((c.get("status") for c in ing.get("conditions") or [] if c.get("type") == "Admitted"), "?")
        return f"{spec.get('host', '')} admitted={adm}"
    if k == "PersistentVolumeClaim":
        return st.get("phase", "")
    if k == "HorizontalPodAutoscaler":
        return f"{st.get('currentReplicas', 0)} replicas ({spec.get('minReplicas', 1)}-{spec.get('maxReplicas')})"
    if k == "ResourceQuota":
        return ", ".join(f"{r} {st.get('used', {}).get(r, '0')}/{v}" for r, v in (st.get("hard") or {}).items())[:120]
    return ""


def _manager(o: dict) -> str:
    managers = [m.get("manager", "") for m in o.get("metadata", {}).get("managedFields") or [] if m.get("operation") in ("Apply", "Update")]
    people = [m for m in managers if m in ("HashiCorp", "Terraform") or m.startswith("kubectl") or m == "oc"]
    return ", ".join(dict.fromkeys(people))
