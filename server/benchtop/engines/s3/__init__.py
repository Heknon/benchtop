"""The S3 engine (the S3 course).

Each code run gets RGW users of its own (``run-<id>``, a peer, an IAM account
when the lesson asks) and buckets ``run-<id>-<name>`` on the shared Ceph RGW,
so any number of people can run lessons at once. Learner code talks to the
store through the request tap, which records every request against the run
(and can answer 503 SlowDown). Checks read the store as the owner, try
operations as other identities, fetch URLs the program printed, and read the
tap's records. Incidents get a read-only console that runs as the auditor.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from ... import runner
from ...config import env
from ...plugins import Lesson
from ..base import Engine, sse
from . import checks
from . import console as s3console
from .admin import RGWAdmin, usage_of
from .runs import AWS_CONFIG, Lifecycle, blocking, client
from .store import Identity, Run, Store
from .tap import Tap

log = logging.getLogger("benchtop.s3")


@dataclass
class S3Settings:
    port: int = 8000
    runner_url: str = ""
    run_timeout: float = 30
    environment: str = "lab"
    # The gateway itself, as the engine reaches it (checks, setup, admin API).
    rgw_url: str = field(default_factory=lambda: env("BENCHTOP_S3_RGW_URL", "http://s3store:7480"))
    admin_key: str = field(default_factory=lambda: env("BENCHTOP_S3_ADMIN_KEY", "LABADMIN"))
    admin_secret: str = field(default_factory=lambda: env("BENCHTOP_S3_ADMIN_SECRET", "LABADMINSECRET"))
    # The request tap: where it listens, how learner code reaches it, how the engine does.
    tap_host: str = field(default_factory=lambda: env("BENCHTOP_S3_TAP_HOST", "0.0.0.0"))
    tap_port: int = field(default_factory=lambda: int(env("BENCHTOP_S3_TAP_PORT", "7481")))
    runner_endpoint: str = field(default_factory=lambda: env("BENCHTOP_S3_RUNNER_ENDPOINT", "http://127.0.0.1:7481"))
    tap_internal: str = field(default_factory=lambda: env("BENCHTOP_S3_TAP_INTERNAL", "http://127.0.0.1:7481"))
    # Where the gateway delivers bucket notifications for a run (the API, as RGW reaches it).
    sink_base: str = field(default_factory=lambda: env("BENCHTOP_S3_SINK_BASE", "http://127.0.0.1:8000"))
    # Scenario: service keys start with this; the auditor reads the scenario's buckets.
    service_prefix: str = field(default_factory=lambda: env("BENCHTOP_S3_SERVICE_PREFIX", "DOCSHARE"))
    auditor_key: str = field(default_factory=lambda: env("BENCHTOP_S3_AUDITOR_KEY", "DOCSHAREAUDITOR"))
    auditor_secret: str = field(default_factory=lambda: env("BENCHTOP_S3_AUDITOR_SECRET", "docshare-lab-secret"))
    scenario_buckets: list[str] = field(default_factory=lambda: [b for b in env("BENCHTOP_S3_SCENARIO_BUCKETS", "docshare-docs,docshare-state").split(",") if b])
    keep_s: float = field(default_factory=lambda: float(env("BENCHTOP_S3_KEEP_S", "600")))  # buckets outlive their run this long
    lc_day_s: float = field(default_factory=lambda: float(env("BENCHTOP_S3_LC_DAY_S", "10")))
    grafana_url: str = field(default_factory=lambda: env("BENCHTOP_S3_GRAFANA_URL", env("GRAFANA_PUBLIC_URL", "http://localhost:3000")))


class ConsoleRequest(BaseModel):
    line: str


class S3Engine(Engine):
    name = "s3"
    run_kinds = ("code",)
    checks = checks

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        s = self.settings
        self.s = S3Settings(port=s.port, runner_url=s.runner_url, run_timeout=s.run_timeout, environment=s.environment)
        self.store = Store()
        self.admin = RGWAdmin(self.s.rgw_url, self.s.admin_key, self.s.admin_secret, self.http)
        self.tap = Tap(self.s.rgw_url, self.on_record)
        self.tap.service_prefix = self.s.service_prefix
        self.tap.extra_metrics = self.bucket_metrics
        self.lc = Lifecycle(self.admin, self.tap, self.store, self.s)
        self.tasks: list[asyncio.Task] = []
        self._bucket_metrics = ""

    # ------------------------------------------------------------ lifecycle
    async def startup(self) -> None:
        if self.settings.environment == "unit":
            return
        self.tasks.append(asyncio.create_task(self.tap.serve(self.s.tap_host, self.s.tap_port)))
        self.tasks.append(asyncio.create_task(self.lc.sweep()))
        self.tasks.append(asyncio.create_task(self.export_buckets()))

    async def shutdown(self) -> None:
        for t in self.tasks:
            t.cancel()
        await self.tap.close()

    def on_record(self, run_id: str, rec: dict) -> None:
        run = self.store.get(run_id)
        if run is not None:
            run.add_record(rec)

    # ------------------------------------------------------------ scenario bucket exporter
    def bucket_metrics(self) -> str:
        return self._bucket_metrics

    async def export_buckets(self) -> None:
        """Gauges for the scenario's buckets, served with the tap's metrics (scraped every 15 s)."""
        await asyncio.sleep(3)
        while True:
            lines = [
                "# HELP s3_bucket_objects Current objects in a bucket (latest versions, delete markers excluded).", "# TYPE s3_bucket_objects gauge",
                "# HELP s3_bucket_versions Stored object versions in a bucket, current and noncurrent.", "# TYPE s3_bucket_versions gauge",
                "# HELP s3_bucket_bytes Bytes stored in a bucket: all versions, plus parts of unfinished multipart uploads.", "# TYPE s3_bucket_bytes gauge",
                "# HELP s3_bucket_incomplete_uploads Multipart uploads started and neither completed nor aborted.", "# TYPE s3_bucket_incomplete_uploads gauge",
                "# HELP s3_bucket_upload_parts Parts stored for incomplete multipart uploads (rgw.multimeta).", "# TYPE s3_bucket_upload_parts gauge",
            ]
            s3 = client(self.s.rgw_url, self.s.auditor_key, self.s.auditor_secret, retries=1)
            for b in self.s.scenario_buckets:
                try:
                    u = usage_of(await self.admin.bucket_stats(b))
                    vs = ms = cur = 0

                    def count():
                        nv = nm = nc = 0
                        kw = {"Bucket": b}
                        while True:
                            r = s3.list_object_versions(**kw)
                            for v in r.get("Versions", []):
                                nv += 1
                                nc += 1 if v.get("IsLatest") else 0
                            nm += len(r.get("DeleteMarkers", []))
                            if not r.get("IsTruncated") or nv > 200000:
                                return nv, nm, nc
                            kw["KeyMarker"] = r.get("NextKeyMarker")
                            if r.get("NextVersionIdMarker"):
                                kw["VersionIdMarker"] = r["NextVersionIdMarker"]

                    vs, ms, cur = await blocking(count)
                    ups = await blocking(lambda: len(s3.list_multipart_uploads(Bucket=b).get("Uploads", [])))
                    lines += [f's3_bucket_objects{{bucket="{b}"}} {cur}', f's3_bucket_versions{{bucket="{b}"}} {vs}', f's3_bucket_bytes{{bucket="{b}"}} {u["size"] + u["multimeta_size"]}',
                              f's3_bucket_incomplete_uploads{{bucket="{b}"}} {ups}', f's3_bucket_upload_parts{{bucket="{b}"}} {u["multimeta_objects"]}']
                except Exception as e:  # bucket not there yet (scenario starting)
                    log.debug("bucket exporter %s: %s", b, e)
            self._bucket_metrics = "\n".join(lines) + "\n"
            await asyncio.sleep(10)

    # ------------------------------------------------------------ meta
    def meta(self) -> dict:
        return super().meta() | {"grafana_url": self.s.grafana_url, "lc_day_s": self.s.lc_day_s, "scenario_buckets": self.s.scenario_buckets}

    async def health(self) -> dict:
        async def store() -> dict:
            try:
                info = await asyncio.wait_for(self.admin.info(), timeout=3)
                return {"ok": True, "detail": f"RGW up (cluster {str((info.get('info') or {}).get('storage_backends', [{}])[0].get('cluster_id', '?'))[:8]})"}
            except Exception as e:
                return {"ok": False, "detail": f"RGW unreachable ({type(e).__name__})"}

        base, st, run = await asyncio.gather(super().health(), store(), self.runner_health())
        return base | {"store": st, "runner": run}

    def lesson_extras(self, lesson: Lesson) -> dict:
        if lesson.kind != "code":
            return {"env": {}}
        fake = Run(id="<id>", lesson=lesson.id, code="")
        fake.identities["owner"] = Identity("owner", "run-<id>", "<access-key>", "<secret-key>")
        env_ = self.lc.env(fake, lesson)
        for k in list(env_):
            if k.endswith("_SECRET_ACCESS_KEY"):
                env_[k] = "<secret-key>"
        return {"env": env_}

    # ------------------------------------------------------------ runs
    def active_for(self, user_id: str) -> bool:
        return self.store.active_for(user_id) is not None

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

    async def drive(self, run: Run, lesson: Lesson) -> None:
        rt = lesson.meta.get("runtime") or {}
        spec = lesson.meta.get("s3") or {}
        timeout = min(float(rt.get("timeout", self.settings.run_timeout)), max(self.settings.run_timeout * 3, 90))
        run.status = "running"
        run.emit("status")
        try:
            await self.lc.setup(run, lesson)
        except Exception as e:
            log.exception("setup failed for %s", run.id)
            self.say(run, f"Could not prepare the store for this run: {e}. Is the object store up?")
            run.exit_code, run.status = -1, "error"
            run.ended_at = time.time()
            run.emit("status")
            return
        env_ = self.lc.env(run, lesson)
        names = ", ".join(run.buckets.values()) or "none"
        self.say(run, f"buckets ready: {names}")
        files = {name: f["content"] for name, f in lesson.files.items() if name not in ("starter", "solution") and f.get("content") is not None and f.get("ship", True)}
        files["aws_config"] = AWS_CONFIG
        mem = int(rt.get("memory_mb", 1024))
        events = (
            runner.execute_remote(self.settings.runner_url, run.code, env_, timeout=timeout, auto_instrument=False, files=files)
            if self.settings.runner_url
            else runner.execute_local(run.code, env_, timeout=timeout, auto_instrument=False, memory_mb=mem, files=files)
        )
        run.started_at = time.time()
        try:
            async for ev in events:
                if ev["type"] == "output":
                    line = {"stream": ev["stream"], "text": ev["text"], "t": ev.get("t")}
                    if len(run.output) < 4000:
                        run.output.append(line)
                        run.emit("output", line)
                elif ev["type"] == "start":
                    self.say(run, f"$ {ev['command']}")
                elif ev["type"] == "exit":
                    run.exit_code = ev["code"]
                    run.duration_ms = ev["duration_ms"]
        except Exception as e:  # runner crashed
            log.exception("run %s failed", run.id)
            self.say(run, f"Runner error: {e}")
            run.exit_code = -1
        run.ended_at = time.time()
        run.status = "collecting"
        run.emit("status")
        await self.collect(run, lesson, spec)

    async def collect(self, run: Run, lesson: Lesson, spec: dict) -> None:
        lesson_checks = [c for c in lesson.checks() if c["type"] not in checks.DEFERRED]
        ctx = {"lc": self.lc, "output": run.output, "exit_code": run.exit_code, "collecting": True}
        run.checks = await checks.evaluate(lesson_checks, run, ctx)
        run.emit("status")
        ctx["collecting"] = False
        try:
            run.checks = await checks.evaluate(lesson_checks, run, ctx)
            days = float(spec.get("wait_days", 0))
            if days:
                # Lifecycle runs on the gateway's schedule: poll until the store has done its work.
                deadline = time.time() + days * self.s.lc_day_s + float(spec.get("wait_extra_s", 25))
                self.say(run, f"waiting for lifecycle: up to {days:g} lab days ({days * self.s.lc_day_s:.0f} s; one lab day is {self.s.lc_day_s:g} s)")
                while time.time() < deadline and any(c["status"] != checks.PASS for c in run.checks if c["type"] in checks.SLOW):
                    for c in run.checks:
                        if c["type"] in checks.SLOW and c["status"] != checks.PASS:
                            c["status"], c["detail"] = checks.PENDING, f"waiting for lifecycle ({int(deadline - time.time())} s left): {c['detail']}"
                    run.emit("status")
                    await asyncio.sleep(3)
                    run.checks = await checks.evaluate(lesson_checks, run, ctx, only=checks.SLOW, previous=run.checks)
        except Exception as e:
            log.exception("collect failed for %s", run.id)
            self.say(run, f"Could not read the store after the run: {e}")
        try:
            run.store_view = await self.lc.snapshot(run)
        except Exception as e:
            log.warning("snapshot failed for %s: %s", run.id, e)
        run.status = "done" if run.exit_code == 0 else "error"
        run.emit("status")
        await self.save(run)

    async def run_events(self, run: Run, request: Request) -> StreamingResponse:
        async def stream():
            q = run.subscribe()
            try:
                yield sse("snapshot", run.full())
                last_r, dirty_r, dirty_status = 0.0, False, False
                while True:
                    try:
                        kind, data = await asyncio.wait_for(q.get(), timeout=0.25)
                        if kind == "output":
                            yield sse("output", data)
                        elif kind == "requests":
                            dirty_r = True
                        elif kind == "status":
                            dirty_status = True
                    except asyncio.TimeoutError:
                        pass
                    now = time.monotonic()
                    if dirty_r and now - last_r > 0.5:
                        yield sse("requests", run.requests_view())
                        dirty_r, last_r = False, now
                    if dirty_status:
                        yield sse("status", run.summary())
                        dirty_status = False
                    if await request.is_disconnected():
                        break
                    if run.status in ("done", "error") and q.empty():
                        yield sse("requests", run.requests_view())
                        yield sse("store", run.store_view)
                        yield sse("status", run.summary())
                        yield "event: end\ndata: {}\n\n"
                        break
            finally:
                run.unsubscribe(q)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ------------------------------------------------------------ routes
    def install(self) -> None:
        app, store, s = self.app, self.store, self.s
        cid = self.course.id
        catalog = app.state.catalog

        @app.post("/s3sink/{run_id}", include_in_schema=False)
        async def sink(run_id: str, request: Request) -> JSONResponse:
            """Bucket notifications for a run, pushed by the gateway. The run id is the capability."""
            run = store.get(run_id)
            if not run:
                raise HTTPException(404, "Unknown run")
            try:
                body = await request.json()
            except ValueError:
                body = {"raw": (await request.body()).decode(errors="replace")[:2000]}
            if len(run.webhook) < 5000:
                run.webhook.append(body if isinstance(body, dict) else {"raw": body})
            return JSONResponse({"ok": True})

        def console_lesson(pack: str, slug: str) -> Lesson:
            found = catalog.lesson(f"{pack}/{slug}")
            if not found or found[0].id != cid:
                raise HTTPException(404, f"No S3 lesson {pack}/{slug}")
            lesson = found[1]
            if not lesson.meta.get("console"):
                raise HTTPException(400, "This lesson has no console.")
            return lesson

        @app.post("/api/lessons/{pack}/{slug}/console")
        async def console(pack: str, slug: str, req: ConsoleRequest) -> dict:
            console_lesson(pack, slug)
            return await s3console.run_line(req.line, s.rgw_url, s.auditor_key, s.auditor_secret, self.admin)

        @app.get(f"/api/courses/{cid}/runs/{{run_id}}/requests")
        async def run_requests(run_id: str, request: Request) -> dict:
            run = store.get(run_id)
            if not run or (run.user_id != request.state.user.id and request.state.user.role != "admin"):
                raise HTTPException(404, "Unknown run")
            return run.requests_view(limit=5000)
