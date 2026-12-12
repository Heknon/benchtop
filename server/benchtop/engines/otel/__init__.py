"""The OpenTelemetry engine (the observability course, formerly Signal Lab).

Learner code runs under ``opentelemetry-instrument`` and exports OTLP through
the Collector; the Collector also forwards a copy to the lab's own tap
(``/tap/v1/{signal}``), which files each span, metric point and log under the
run that produced it. Checks grade what arrived, and the engine then asks each
backend whether the run's telemetry was indexed there too.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import yaml
from fastapi import HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from ... import runner
from ...config import env, env_bool
from ...plugins import Lesson
from ..base import Engine, sse
from . import checks, otlp
from .store import RUN_ATTR, Run, Store

log = logging.getLogger("benchtop.otel")


def _collector_paths(raw: str) -> list[str]:
    if "--config" in raw:
        return [tok.split("=", 1)[1] for tok in raw.split() if tok.startswith("--config=")]
    return [x.strip() for x in raw.split(",") if x.strip()]


@dataclass
class OtelSettings:
    # Where learner code sends OTLP. In compose/Helm this is the Collector;
    # in dev it defaults to the lab's own tap so nothing else is needed.
    otlp_endpoint: str = field(default_factory=lambda: env("BENCHTOP_OTEL_OTLP_ENDPOINT"))
    collector_health_url: str = field(default_factory=lambda: env("BENCHTOP_OTEL_COLLECTOR_HEALTH_URL"))
    # Either a comma list of paths or the collector's own "--config=a --config=b" args.
    collector_configs: list[str] = field(default_factory=lambda: _collector_paths(env("BENCHTOP_OTEL_COLLECTOR_CONFIGS")))
    # Where a lesson's sandbox Collector (in the runner) sends its output.
    tap_url: str = field(default_factory=lambda: env("BENCHTOP_TAP_URL"))
    # Learner runs wait at most this long for late telemetry.
    max_settle_s: float = field(default_factory=lambda: float(env("BENCHTOP_OTEL_MAX_SETTLE", "6")))
    confirm_backends: bool = field(default_factory=lambda: env_bool("BENCHTOP_OTEL_CONFIRM_BACKENDS", True))


def deep_merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in b.items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


class OtelEngine(Engine):
    name = "otel"
    run_kinds = ("code", "collector")
    checks = checks

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.o = OtelSettings()
        self.store = Store()
        self.app.state.otel_store = self.store

    # ------------------------------------------------------------ settings
    @property
    def tap_url(self) -> str:
        return self.o.tap_url or f"http://127.0.0.1:{self.settings.port}/tap"

    @property
    def otlp_endpoint(self) -> str:
        return self.o.otlp_endpoint or f"http://127.0.0.1:{self.settings.port}/tap"

    def run_env(self, lesson: Lesson, run_id: str) -> dict[str, str]:
        rt = lesson.meta.get("runtime") or {}
        service = rt.get("service", "lab-app")
        resource = {RUN_ATTR: run_id, "signal_lab.lesson": lesson.id, "deployment.environment.name": self.settings.environment, "service.version": "1.0.0"}
        env_ = {
            "OTEL_SERVICE_NAME": service,
            "OTEL_RESOURCE_ATTRIBUTES": ",".join(f"{k}={v}" for k, v in resource.items()),
            "OTEL_EXPORTER_OTLP_ENDPOINT": self.otlp_endpoint,
            "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
            "OTEL_TRACES_EXPORTER": "otlp",
            "OTEL_METRICS_EXPORTER": "otlp",
            "OTEL_LOGS_EXPORTER": "otlp",
            "OTEL_METRIC_EXPORT_INTERVAL": "1000",
            "OTEL_BSP_SCHEDULE_DELAY": "200",
            "OTEL_BLRP_SCHEDULE_DELAY": "200",
            "OTEL_SEMCONV_STABILITY_OPT_IN": "http",
            "OTEL_PYTHON_DISABLED_INSTRUMENTATIONS": "",
        }
        scenario = self.rt.registry.scenario()
        if scenario:
            env_ |= scenario.runner_env()
        env_ |= {k: str(v) for k, v in (rt.get("env") or {}).items()}
        return env_

    def lesson_extras(self, lesson: Lesson) -> dict:
        if lesson.kind not in self.run_kinds:
            return {"env": {}}
        return {"env": {k: v for k, v in self.run_env(lesson, "<run-id>").items() if v != ""}}

    def meta(self) -> dict:
        return super().meta() | {
            "otlp_endpoint": self.otlp_endpoint,
            "collector": bool(self.o.collector_health_url or self.o.collector_configs),
        }

    async def health(self) -> dict:
        async def collector() -> dict:
            if not self.o.collector_health_url:
                return {"ok": True, "detail": "direct (no collector)", "mode": "direct"}
            try:
                r = await self.http.get(self.o.collector_health_url, timeout=2)
                return {"ok": r.status_code == 200, "detail": f"HTTP {r.status_code}", "mode": "collector"}
            except httpx.HTTPError as e:
                return {"ok": False, "detail": type(e).__name__, "mode": "collector"}

        base, col, run = await asyncio.gather(super().health(), collector(), self.runner_health())
        return base | {"collector": col, "runner": run, "tap": self.store.stats}

    # ------------------------------------------------------------ runs
    async def start_run(self, lesson: Lesson, code: str, user) -> dict:
        if lesson.kind not in self.run_kinds:
            raise HTTPException(400, "This lesson has nothing to run.")
        run = self.store.create(lesson.id, code, user.id)
        asyncio.create_task(self.drive(run, lesson))
        return run.summary()

    def active_for(self, user_id: str) -> bool:
        return self.store.active_for(user_id)

    async def drive(self, run: Run, lesson: Lesson) -> None:
        rt = lesson.meta.get("runtime") or {}
        timeout = min(float(rt.get("timeout", self.settings.run_timeout)), self.settings.run_timeout * 2)
        auto = bool(rt.get("auto_instrument", True))
        env_ = self.run_env(lesson, run.id)
        run.status = "running"
        run.emit("status")
        code, extra = run.code, {}
        if lesson.kind == "collector":
            # The learner wrote a Collector config; the lesson's traffic script runs through it.
            traffic = lesson.files.get("traffic")
            code = traffic["content"] if traffic else "print('this lesson has no traffic.py')"
            extra = {"collector_config": run.code, "tap_url": self.tap_url, "settle_s": float((lesson.meta.get("collector") or {}).get("settle_s", 3))}
        events = (
            runner.execute_remote(self.settings.runner_url, code, env_, timeout=timeout, auto_instrument=auto, **extra)
            if self.settings.runner_url
            else runner.execute_local(code, env_, timeout=timeout, auto_instrument=auto, **extra)
        )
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
            line = {"stream": "system", "text": f"Runner error: {e}"}
            run.output.append(line)
            run.emit("output", line)
            run.exit_code = -1
        run.status = "collecting"
        run.emit("status")
        await self.finish_with_checks(run, lesson)

    async def finish_with_checks(self, run: Run, lesson: Lesson) -> None:
        lesson_checks = [c for c in lesson.checks() if c["type"] not in checks.DEFERRED]
        exit_seen = time.monotonic()
        # The SDK flushes on exit, so the run's own telemetry is in by now; the minimum
        # only covers stragglers. Goals still failing keep waiting (quiet_s / max_settle).
        min_settle, max_settle = 0.6, float(lesson.meta.get("settle_s", self.o.max_settle_s))
        # Late telemetry (the shop's half of a trace) arrives within ~2 s of the last batch.
        quiet_s = 2.0
        needs_telemetry = any(c["type"] in ("span", "trace", "metric", "log") for c in lesson_checks)
        while True:
            ctx = {"collecting": True, "output": run.output, "exit_code": run.exit_code}
            run.checks = checks.evaluate(lesson_checks, run.telemetry(), ctx)
            run.emit("status")
            elapsed = time.monotonic() - exit_seen
            all_pass = all(c["status"] == checks.PASS for c in run.checks)
            quiet = time.monotonic() - max(exit_seen, run.last_telemetry) >= quiet_s
            if elapsed >= max_settle or (elapsed >= min_settle and (all_pass or not needs_telemetry or quiet)):
                break
            await asyncio.sleep(0.3)
        ctx = {"collecting": False, "output": run.output, "exit_code": run.exit_code}
        run.checks = checks.evaluate(lesson_checks, run.telemetry(), ctx)
        run.status = "done" if run.exit_code == 0 else "error"
        run.emit("status")
        try:
            await self.db.save_run(run.user_id, run.summary() | {"code": run.code})
        except Exception:
            log.exception("could not save run %s", run.id)
        if self.o.confirm_backends:
            asyncio.create_task(self.confirm_backends(run))

    async def confirm_backends(self, run: Run) -> None:
        """Ask each backend whether this run's telemetry landed there."""
        targets = []
        trace_id = run.spans[0]["trace_id"] if run.spans else None
        metric = next(iter(run.series.values()), None)
        for b in self.rt.registry.enabled_backends:
            if not b.adapter:
                continue
            caps = set(b.manifest.get("capabilities", []))
            entry: dict[str, Any] = {"title": b.title, "signals": {}}
            if trace_id and "traces" in caps:
                entry["signals"]["traces"] = {"state": "pending", "trace_id": trace_id, "url": b.adapter.link("trace", {"trace_id": trace_id})}
            if metric and "metrics" in caps:
                entry["signals"]["metrics"] = {"state": "pending", "metric": metric["name"], "url": b.adapter.link("metric", {"name": metric["name"]})}
            if run.logs and "logs" in caps:
                entry["signals"]["logs"] = {"state": "pending", "url": b.adapter.link("logs", {"run_id": run.id})}
            if entry["signals"]:
                run.backends[b.id] = entry
                targets.append(b)
        if not targets:
            return
        run.emit("status")
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            pending = False
            for b in targets:
                for signal, st in run.backends[b.id]["signals"].items():
                    if st["state"] != "pending":
                        continue
                    try:
                        if signal == "traces":
                            found = await b.adapter.find_trace(st["trace_id"])
                        elif signal == "metrics":
                            found = await b.adapter.find_metric(st["metric"], metric["service"])
                        else:
                            found = await b.adapter.find_logs(run.id)
                    except Exception as e:
                        log.debug("confirm %s/%s failed: %s", b.id, signal, e)
                        found = False
                    if found is None:
                        st["state"] = "unsupported"
                    elif found:
                        st["state"] = "found"
                        st["after_ms"] = round((time.time() - run.created) * 1000)
                    else:
                        pending = True
            run.emit("status")
            if not pending:
                return
            await asyncio.sleep(2)
        for b in targets:
            for st in run.backends[b.id]["signals"].values():
                if st["state"] == "pending":
                    st["state"] = "missing"
        run.emit("status")

    async def run_events(self, run: Run, request: Request) -> StreamingResponse:
        async def stream():
            q = run.subscribe()
            try:
                yield sse("snapshot", run.snapshot())
                last_tel, dirty_tel, dirty_status = 0.0, False, False
                while True:
                    try:
                        kind, data = await asyncio.wait_for(q.get(), timeout=0.25)
                        if kind == "output":
                            yield sse("output", data)
                        elif kind == "telemetry":
                            dirty_tel = True
                        elif kind == "status":
                            dirty_status = True
                    except asyncio.TimeoutError:
                        pass
                    now = time.monotonic()
                    if dirty_tel and now - last_tel > 0.25:
                        yield sse("telemetry", run.telemetry())
                        dirty_tel, last_tel = False, now
                    if dirty_status:
                        yield sse("status", run.summary())
                        dirty_status = False
                    if await request.is_disconnected():
                        break
                    finished = run.status in ("done", "error") and all(
                        st["state"] != "pending" for b in run.backends.values() for st in b["signals"].values()
                    )
                    if finished and not dirty_tel and q.empty() and time.time() - run.created > 2:
                        await asyncio.sleep(1)  # keep the stream open a little for late telemetry
                        yield sse("telemetry", run.telemetry())
                        yield sse("status", run.summary())
                        yield "event: end\ndata: {}\n\n"
                        break
            finally:
                run.unsubscribe(q)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ------------------------------------------------------------ routes
    def install(self) -> None:
        app, store, o = self.app, self.store, self.o

        @app.post("/tap/v1/{signal}", include_in_schema=False)
        async def tap(signal: str, request: Request) -> Response:
            """OTLP/HTTP receiver: the Collector forwards a copy of every signal here."""
            if signal not in otlp.DECODERS:
                raise HTTPException(404)
            body = otlp.decompress(await request.body(), request.headers.get("content-encoding"))
            if "json" in request.headers.get("content-type", ""):
                return JSONResponse({"error": "The lab tap accepts OTLP protobuf; set encoding: proto on the exporter."}, status_code=415)
            try:
                items = otlp.DECODERS[signal](body)
            except Exception as e:
                log.warning("tap: could not decode %s payload: %s", signal, e)
                return Response(status_code=400)
            {"traces": store.ingest_spans, "metrics": store.ingest_points, "logs": store.ingest_logs}[signal](items)
            return Response(content=otlp.EMPTY_RESPONSES[signal], media_type="application/x-protobuf")

        @app.get(f"/api/courses/{self.course.id}/collector")
        async def collector_config() -> dict:
            files, merged = [], {}
            for path in o.collector_configs:
                p = Path(path)
                if p.exists():
                    text = p.read_text()
                    files.append({"name": p.name, "path": str(p), "content": text})
                    try:
                        merged = deep_merge(merged, yaml.safe_load(text) or {})
                    except yaml.YAMLError:
                        pass
            pipelines = (merged.get("service") or {}).get("pipelines") or {}
            return {"files": files, "pipelines": pipelines, "components": {k: list((merged.get(k) or {}).keys()) for k in ("receivers", "processors", "exporters", "connectors", "extensions")}}


__all__ = ["OtelEngine", "json", "os"]
