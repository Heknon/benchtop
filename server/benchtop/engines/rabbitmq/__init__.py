"""The RabbitMQ engine (the RabbitMQ course, formerly RabbitMQ Lab).

Each code run gets a vhost and user of its own on the shared three-node cluster
(``run-<id>``), so any number of people can run lessons at once. Checks read
what the broker did: its topology, message stats, events from the event
exchange, the firehose trace, and side effects consumers applied through the
ledger. Task lessons open a workspace: a vhost of the learner's own, or a
throwaway sandbox cluster they may break, operated through a console that runs
``rabbitmqctl`` and friends on a node through the controller.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from ... import runner
from ...config import env, env_list
from ...plugins import Lesson
from ..base import Engine, sse
from . import checks
from .broker import Broker
from .controller import ControllerClient
from .events import EventListener
from .runs import Lifecycle
from .store import Run, Store
from .workspaces import Workspaces

log = logging.getLogger("benchtop.rabbitmq")


@dataclass
class RabbitSettings:
    """Everything the engine's modules read from ``settings``: platform fields
    plus the broker's addresses (``BENCHTOP_RABBITMQ_*``)."""

    port: int = 8000
    runner_url: str = ""
    run_timeout: float = 30
    environment: str = "lab"
    # The lab talks to the management API; learner code gets AMQP URLs.
    mgmt_url: str = field(default_factory=lambda: env("BENCHTOP_RABBITMQ_MGMT_URL", "http://rmq1:15672"))
    mgmt_user: str = field(default_factory=lambda: env("BENCHTOP_RABBITMQ_MGMT_USER", "guest"))
    mgmt_password: str = field(default_factory=lambda: env("BENCHTOP_RABBITMQ_MGMT_PASSWORD", "guest"))
    # Host the lab itself uses for AMQP (event stream, bulk publishing).
    amqp_host: str = field(default_factory=lambda: env("BENCHTOP_RABBITMQ_AMQP_HOST", "rmq1"))
    amqp_port: int = field(default_factory=lambda: int(env("BENCHTOP_RABBITMQ_AMQP_PORT", "5672")))
    # Host and node list as learner code sees them (inside the runner network).
    runner_amqp_host: str = field(default_factory=lambda: env("BENCHTOP_RABBITMQ_RUNNER_AMQP_HOST", "rmq1"))
    nodes: list[str] = field(default_factory=lambda: env_list("BENCHTOP_RABBITMQ_NODES", "rmq1,rmq2,rmq3"))
    # Where learner consumers reach the ledger (the lab), as seen from the runner.
    ledger_base: str = field(default_factory=lambda: env("BENCHTOP_RABBITMQ_LEDGER_BASE", "http://127.0.0.1:8000"))
    # The controller: node faults, CLI execution in nodes, sandboxes, PerfTest.
    controller_url: str = field(default_factory=lambda: env("BENCHTOP_RABBITMQ_CONTROLLER_URL"))
    # Links shown to the learner (their browser, not the lab's network).
    public_mgmt_url: str = field(default_factory=lambda: env("BENCHTOP_RABBITMQ_PUBLIC_MGMT_URL", "http://localhost:15672"))
    grafana_url: str = field(default_factory=lambda: env("BENCHTOP_RABBITMQ_GRAFANA_URL", env("GRAFANA_PUBLIC_URL", "http://localhost:3000")))
    # Sandboxes are whole clusters: cap them, and reap idle ones.
    max_sandboxes: int = field(default_factory=lambda: int(env("BENCHTOP_RABBITMQ_MAX_SANDBOXES", "6")))
    sandbox_idle_s: float = field(default_factory=lambda: float(env("BENCHTOP_RABBITMQ_SANDBOX_IDLE", "1200")))


class ConsoleRequest(BaseModel):
    line: str
    node: str = "rmq1"


class RabbitEngine(Engine):
    name = "rabbitmq"
    run_kinds = ("code", "config")
    checks = checks

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        s = self.settings
        self.r = r = RabbitSettings(port=s.port, runner_url=s.runner_url, run_timeout=s.run_timeout, environment=s.environment)
        self.store = Store()
        self.broker = Broker(r.mgmt_url, r.mgmt_user, r.mgmt_password, r.amqp_host, r.amqp_port)
        self.controller = ControllerClient(r.controller_url, self.http) if r.controller_url else None
        self.lifecycle = Lifecycle(self.broker, r, self.controller)
        self.workspaces = Workspaces(self.broker, self.controller, r)
        self.tasks: list[asyncio.Task] = []

    # ------------------------------------------------------------ lifecycle
    async def startup(self) -> None:
        if self.settings.environment == "unit":
            return
        EventListener(self.r.amqp_host, self.r.amqp_port, self.r.mgmt_user, self.r.mgmt_password, self.on_event).start()
        self.tasks.append(asyncio.create_task(self.lifecycle.sweep()))

        async def reap() -> None:
            while True:
                await asyncio.sleep(120)
                try:
                    await self.workspaces.reap(sandbox_idle_s=self.r.sandbox_idle_s)
                except Exception as e:  # never let the reaper die
                    log.warning("sandbox reaper: %s", e)

        self.tasks.append(asyncio.create_task(reap()))

    async def shutdown(self) -> None:
        for t in self.tasks:
            t.cancel()
        await self.broker.close()

    def on_event(self, vhost: str | None, ev: dict) -> None:
        run = self.store.for_vhost(vhost) if vhost else None
        if run is not None:
            run.add_event(ev)
        if vhost:
            self.workspaces.on_event(vhost, ev)

    # ------------------------------------------------------------ meta
    def meta(self) -> dict:
        return super().meta() | {
            "nodes": self.r.nodes,
            "management_url": self.r.public_mgmt_url,
            "grafana_url": self.r.grafana_url,
            "controller": bool(self.r.controller_url),
        }

    async def health(self) -> dict:
        async def cluster() -> dict:
            try:
                nodes = await asyncio.wait_for(self.broker.nodes(), timeout=3)
                up = [n["name"] for n in nodes if n["running"]]
                return {"ok": bool(up), "detail": f"{len(up)}/{len(nodes)} nodes running", "nodes": nodes}
            except Exception as e:
                return {"ok": False, "detail": f"management API unreachable ({type(e).__name__})"}

        base, cl, run = await asyncio.gather(super().health(), cluster(), self.runner_health())
        return base | {"cluster": cl, "runner": run}

    def lesson_extras(self, lesson: Lesson) -> dict:
        if lesson.kind != "code":
            return {"env": {}}
        fake = Run(id="<id>", lesson=lesson.id, code="")
        fake.vhost = fake.user = "run-<id>"
        fake.password = "<password>"
        return {"env": self.lifecycle.env(fake, lesson)}

    # ------------------------------------------------------------ runs
    def active_for(self, user_id: str) -> bool:
        return self.store.active_for(user_id)

    async def start_run(self, lesson: Lesson, code: str, user) -> dict:
        if lesson.kind not in self.run_kinds:
            raise HTTPException(400, "This lesson has nothing to run.")
        run = self.store.create(lesson.id, code, user.id)
        asyncio.create_task(self.drive(run, lesson))
        return run.summary()

    def run_snapshot(self, run: Run) -> dict:
        return run.full()

    async def save(self, run: Run) -> None:
        try:
            await self.db.save_run(run.user_id, run.summary() | {"code": run.code})
        except Exception:
            log.exception("could not save run %s", run.id)

    def say(self, run: Run, text: str, stream: str = "system") -> None:
        line = {"stream": stream, "text": text, "t": run.ms()}
        run.output.append(line)
        run.emit("output", line)

    async def finish_with_checks(self, run: Run, lesson: Lesson) -> None:
        lesson_checks = [c for c in lesson.checks() if c["type"] not in checks.DEFERRED]
        run.checks = checks.evaluate(lesson_checks, run.broker(), {"collecting": True, "output": run.output, "exit_code": run.exit_code})
        run.emit("status")
        try:
            await self.lifecycle.collect(run, lesson)
        except Exception as e:
            log.exception("collect failed for %s", run.id)
            run.output.append({"stream": "system", "text": f"Could not read the broker after the run: {e}"})
        run.checks = checks.evaluate(lesson_checks, run.broker(), {"collecting": False, "output": run.output, "exit_code": run.exit_code})
        run.status = "done" if run.exit_code == 0 else "error"
        run.emit("status")
        await self.save(run)

    async def drive_config(self, run: Run, lesson: Lesson) -> None:
        """A config lesson: boot a throwaway node with the learner's rabbitmq.conf, read what it applied."""
        controller = self.controller
        run.status = "running"
        run.emit("status")
        if not controller:
            self.say(run, "This deployment has no controller, so it can't boot a sandbox node.")
            run.exit_code = -1
            await self.finish_with_checks(run, lesson)
            return
        spec = dict(lesson.meta.get("sandbox") or {})
        sid = f"cfg-{run.id[:10]}"
        spec["config"] = run.code
        spec["nodes"] = 1
        t0 = time.time()
        self.say(run, "booting a sandbox node with your rabbitmq.conf ...")
        try:
            await controller.sandbox("POST", sid, spec)
            status = None
            while time.time() - t0 < float(spec.get("boot_timeout", 75)):
                await asyncio.sleep(2)
                state = await controller.sandbox("GET", sid)
                if state["nodes"] and state["nodes"][0]["container"] != "running":
                    break
                r = await controller.exec("sbx1", ["rabbitmq-diagnostics", "-q", "status", "--formatter", "json"], sandbox=sid, timeout=15)
                if r.get("code") == 0:
                    try:
                        out = r["output"]
                        status = json.loads(out[out.index("{"):out.rindex("}") + 1])
                        break
                    except ValueError:
                        pass
            if status is None:
                logs = await controller.sandbox_logs(sid, tail=40)
                self.say(run, f"The node did not start (container {logs['container']}). Its last log lines:")
                for ln in logs["logs"].splitlines()[-40:]:
                    self.say(run, ln, "stderr")
                run.exit_code = 1
            else:
                self.say(run, f"node rabbit@sbx1 up in {time.time() - t0:.0f} s; RabbitMQ {status.get('rabbitmq_version')}")
                for cmd in lesson.meta.get("after_boot") or []:
                    r = await controller.exec("sbx1", cmd, sandbox=sid, timeout=30)
                    self.say(run, f"$ {' '.join(cmd)}")
                    for ln in r.get("output", "").splitlines()[-30:]:
                        self.say(run, ln, "stdout")
                run.nodes = [{"name": "rabbit@sbx1", "running": True, **status}]
                run.exit_code = 0
        except Exception as e:
            log.exception("config run %s failed", run.id)
            self.say(run, f"Sandbox error: {e}")
            run.exit_code = -1
        finally:
            run.duration_ms = int((time.time() - t0) * 1000)
            try:
                await controller.sandbox("DELETE", sid)
            except Exception:
                pass
        lesson_checks = [c for c in lesson.checks() if c["type"] not in checks.DEFERRED]
        run.checks = checks.evaluate(lesson_checks, run.broker(), {"collecting": False, "output": run.output, "exit_code": run.exit_code})
        run.status = "done" if run.exit_code == 0 else "error"
        run.emit("status")
        await self.save(run)

    async def drive(self, run: Run, lesson: Lesson) -> None:
        if lesson.kind == "config":
            await self.drive_config(run, lesson)
            return
        rt = lesson.meta.get("runtime") or {}
        timeout = min(float(rt.get("timeout", self.settings.run_timeout)), self.settings.run_timeout * 2)
        run.status = "running"
        run.emit("status")
        try:
            await self.lifecycle.setup(run, lesson)
        except Exception as e:
            log.exception("setup failed for %s", run.id)
            self.say(run, f"Could not prepare a vhost for this run: {e}. Is the cluster up?")
            run.exit_code, run.status = -1, "error"
            run.emit("status")
            return
        env_ = self.lifecycle.env(run, lesson)
        self.say(run, f"vhost {run.vhost} ready")
        files = {name: f["content"] for name, f in lesson.files.items() if name not in ("starter", "solution") and f.get("content") is not None and f.get("ship", True)}
        events = (
            runner.execute_remote(self.settings.runner_url, run.code, env_, timeout=timeout, auto_instrument=False, files=files or None)
            if self.settings.runner_url
            else runner.execute_local(run.code, env_, timeout=timeout, auto_instrument=False, memory_mb=512, files=files or None)
        )
        stop = asyncio.Event()
        watcher = asyncio.create_task(self.lifecycle.watch(run, lesson, stop))
        try:
            async for ev in events:
                if ev["type"] == "output":
                    line = {"stream": ev["stream"], "text": ev["text"], "t": ev.get("t")}
                    run.output.append(line)
                    run.emit("output", line)
                elif ev["type"] == "start":
                    line = {"stream": "system", "text": f"$ {ev['command']}", "t": 0}
                    run.output.append(line)
                    run.emit("output", line)
                elif ev["type"] == "exit":
                    run.exit_code = ev["code"]
                    run.duration_ms = ev["duration_ms"]
        except Exception as e:  # runner crashed
            log.exception("run %s failed", run.id)
            self.say(run, f"Runner error: {e}")
            run.exit_code = -1
        finally:
            stop.set()
            await watcher
        run.status = "collecting"
        run.emit("status")
        await self.finish_with_checks(run, lesson)

    async def run_events(self, run: Run, request: Request) -> StreamingResponse:
        async def stream():
            q = run.subscribe()
            try:
                yield sse("snapshot", run.full())
                last_b, dirty_b, dirty_status = 0.0, False, False
                while True:
                    try:
                        kind, data = await asyncio.wait_for(q.get(), timeout=0.25)
                        if kind == "output":
                            yield sse("output", data)
                        elif kind == "broker":
                            dirty_b = True
                        elif kind == "status":
                            dirty_status = True
                    except asyncio.TimeoutError:
                        pass
                    now = time.monotonic()
                    if dirty_b and now - last_b > 0.5:
                        yield sse("broker", run.broker() | {"live": run.live})
                        dirty_b, last_b = False, now
                    if dirty_status:
                        yield sse("status", run.summary())
                        dirty_status = False
                    if await request.is_disconnected():
                        break
                    if run.status in ("done", "error") and q.empty():
                        yield sse("broker", run.broker() | {"live": run.live})
                        yield sse("status", run.summary())
                        yield "event: end\ndata: {}\n\n"
                        break
            finally:
                run.unsubscribe(q)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ------------------------------------------------------------ routes
    def install(self) -> None:  # noqa: C901
        app, store, broker, workspaces, r = self.app, self.store, self.broker, self.workspaces, self.r
        cid = self.course.id
        catalog = app.state.catalog

        # Ledger: where learner consumers apply side effects. Reached from the runner,
        # outside /api/ (no session); the run id is the capability.
        def ledger_run(run_id: str) -> Run:
            run = store.get(run_id)
            if not run:
                raise HTTPException(404, "Unknown run")
            return run

        @app.post("/ledger/{run_id}/apply", include_in_schema=False)
        async def ledger_apply(run_id: str, body: dict) -> JSONResponse:
            """Apply one side effect (charge a card, send an email). Lessons configure failures."""
            run = ledger_run(run_id)
            from .ledger import decide

            outcome, status, delay = decide(run, body)
            if delay:
                await asyncio.sleep(delay)
            entry = {"id": str(body.get("id")), "key": body.get("key"), "seq": body.get("seq"), "data": body.get("data"), "outcome": outcome, "t": run.ms(),
                     "attempt": sum(1 for e in run.ledger if e["id"] == str(body.get("id"))) + 1}
            if len(run.ledger) < 20000:
                run.ledger.append(entry)
            run.emit("broker")
            return JSONResponse({"outcome": outcome, "attempt": entry["attempt"]}, status_code=status)

        @app.get("/ledger/{run_id}", include_in_schema=False)
        async def ledger_list(run_id: str) -> list[dict]:
            return ledger_run(run_id).ledger

        @app.api_route("/ledger/{run_id}/kv/{key}", methods=["GET", "PUT", "DELETE"], include_in_schema=False)
        async def ledger_kv(run_id: str, key: str, request: Request) -> JSONResponse:
            """A tiny durable key-value store: the consumer's "database" for dedup and checkpoints."""
            run = ledger_run(run_id)
            if request.method == "PUT":
                data = await request.body()
                run.kv[key] = data.decode() if data else "1"
                return JSONResponse({"ok": True})
            if request.method == "DELETE":
                run.kv.pop(key, None)
                return JSONResponse({"ok": True})
            if key not in run.kv:
                return JSONResponse({"found": False}, status_code=404)
            return JSONResponse({"found": True, "value": run.kv[key]})

        # Workspaces and the console (task lessons).
        def ws_lesson(pack: str, slug: str) -> Lesson:
            found = catalog.lesson(f"{pack}/{slug}")
            if not found or found[0].id != cid:
                raise HTTPException(404, f"No RabbitMQ lesson {pack}/{slug}")
            lesson = found[1]
            if lesson.kind not in ("task", "config", "incident", "experiment"):
                raise HTTPException(400, "This lesson has no workspace.")
            return lesson

        def sandbox_quota(lesson: Lesson, user_id: str) -> None:
            if (lesson.meta.get("workspace") or {}).get("type") != "sandbox":
                return
            if workspaces.get(user_id, lesson.id):
                return
            live = sum(1 for ws in workspaces.items.values() if ws.sandbox)
            if live >= r.max_sandboxes:
                raise HTTPException(429, f"All {r.max_sandboxes} sandbox clusters are in use. Try again in a few minutes, or close a sandbox you're not using.")
            # One sandbox per person: opening a new one closes the old.
            for ws in list(workspaces.items.values()):
                if ws.sandbox and ws.user_id == user_id:
                    asyncio.create_task(workspaces.delete(ws))

        base = "/api/lessons/{pack}/{slug}"

        @app.post(base + "/workspace")
        async def workspace_open(pack: str, slug: str, request: Request, reset: bool = False) -> dict:
            lesson = ws_lesson(pack, slug)
            sandbox_quota(lesson, request.state.user.id)
            ws = await workspaces.ensure(request.state.user.id, lesson, reset=reset)
            return ws.public() | {"management_url": r.public_mgmt_url}

        @app.get(base + "/workspace")
        async def workspace_state(pack: str, slug: str, request: Request) -> dict:
            lesson = ws_lesson(pack, slug)
            ws = workspaces.get(request.state.user.id, lesson.id)
            if not ws:
                return {"ready": False}
            out = ws.public() | {"management_url": r.public_mgmt_url}
            if ws.vhost and ws.ready:
                try:
                    out["live"] = await broker.snapshot(ws.vhost)
                except Exception:
                    pass
            return out

        @app.post(base + "/console")
        async def console(pack: str, slug: str, req: ConsoleRequest, request: Request) -> dict:
            lesson = ws_lesson(pack, slug)
            sandbox_quota(lesson, request.state.user.id)
            ws = await workspaces.ensure(request.state.user.id, lesson)
            if not ws.ready:
                raise HTTPException(409, ws.error or "The workspace isn't ready yet.")
            return await workspaces.run_line(ws, req.line, req.node, lesson)

        @app.post(base + "/check")
        async def workspace_check(pack: str, slug: str, request: Request) -> dict:
            """Grade a task: read the workspace (vhost, nodes, console history) and run the checks."""
            lesson = ws_lesson(pack, slug)
            ws = await workspaces.ensure(request.state.user.id, lesson)
            data = await workspaces.snapshot(ws, lesson)
            lesson_checks = [c for c in lesson.checks() if c["type"] not in checks.DEFERRED]
            results = checks.evaluate(lesson_checks, data, {"collecting": False, "output": [], "exit_code": 0})
            try:
                if all(x["status"] == checks.PASS for x in results):
                    await self.db.save_run(request.state.user.id, {"id": f"task-{request.state.user.id[:8]}-{int(time.time())}", "lesson": lesson.id, "status": "done", "exit_code": 0, "checks": results, "code": "\n".join(h["line"] for h in ws.history), "created": time.time()})
            except Exception:
                log.exception("could not save task result")
            return {"checks": results}

        @app.delete(base + "/workspace")
        async def workspace_delete(pack: str, slug: str, request: Request) -> dict:
            lesson = ws_lesson(pack, slug)
            ws = workspaces.get(request.state.user.id, lesson.id)
            if ws:
                await workspaces.delete(ws)
            return {"ok": True}

        # Broker inspector (shared cluster).
        @app.get(f"/api/courses/{cid}/cluster")
        async def cluster_state() -> dict:
            try:
                nodes = await broker.nodes()
                overview = await broker.get("/overview") or {}
            except Exception as e:  # management API down: say so rather than 500
                raise HTTPException(503, f"RabbitMQ management API unreachable ({type(e).__name__})") from None
            return {"nodes": nodes, "cluster_name": overview.get("cluster_name"), "version": overview.get("rabbitmq_version"), "erlang": overview.get("erlang_version"),
                    "totals": overview.get("queue_totals", {}), "rates": {k: (v or {}).get("rate") for k, v in (overview.get("message_stats") or {}).items() if k.endswith("_details")},
                    "object_totals": overview.get("object_totals", {})}

        @app.get(f"/api/courses/{cid}/vhosts/{{vhost}}/snapshot")
        async def vhost_snapshot(vhost: str, request: Request) -> dict:
            """Inspect the pipeline, or one of your own run/workspace vhosts (admins: any lab vhost)."""
            user = request.state.user
            if vhost != "pipeline":
                if not vhost.startswith(("run-", "ws-")):
                    raise HTTPException(403, "Only lab vhosts can be inspected here.")
                run = store.for_vhost(vhost)
                ws = workspaces.by_vhost.get(vhost)
                mine = (run is not None and run.user_id == user.id) or (ws is not None and ws.user_id == user.id)
                if not mine and user.role != "admin":
                    raise HTTPException(403, "That vhost belongs to someone else.")
            return await broker.snapshot(vhost)
