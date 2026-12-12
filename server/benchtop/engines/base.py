from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

from .. import intellisense
from ..course_runtime import CourseRuntime
from ..plugins import Lesson


class Engine:
    """One per live course. Subclasses override what their technology needs."""

    name = "base"
    #: Lesson kinds that run code through POST /api/runs.
    run_kinds: tuple[str, ...] = ()
    #: Lesson kinds whose learner work this engine executes against a live system, by any
    #: route (POST /api/runs or the engine's own jobs). Defaults to ``run_kinds``. The
    #: course builder's lint_lessons.py reads it to reject kinds an engine cannot run.
    code_kinds: tuple[str, ...] | None = None

    @classmethod
    def executes(cls) -> tuple[str, ...]:
        return cls.run_kinds if cls.code_kinds is None else cls.code_kinds
    #: The engine's check module (result, PASS, FAIL, evaluate, DEFERRED, ...).
    checks: Any = None

    def __init__(self, runtime: CourseRuntime, app: FastAPI, db, http: httpx.AsyncClient):
        self.rt = runtime
        self.app = app
        self.db = db
        self.http = http
        self.settings = runtime.settings

    @property
    def course(self):
        return self.rt.course

    # ---- lifecycle
    def install(self) -> None:
        """Register engine-specific routes on the app."""

    async def startup(self) -> None: ...

    async def shutdown(self) -> None: ...

    # ---- what the UI is told
    def meta(self) -> dict:
        reg = self.rt.registry
        scenario = reg.scenario()
        return {
            "engine": self.name,
            "backends": [b.public() for b in reg.backends.values()],
            "scenario": scenario.public() if scenario else None,
            "capabilities": sorted(reg.capabilities()),
            "runs_enabled": self.settings.runs_enabled,
            "runner": "remote" if self.settings.runner_url else "local",
            # Python completions, hover and signatures in the code editor (the site has Jedi).
            "intellisense": intellisense.available(),
        }

    async def health(self) -> dict:
        reg = self.rt.registry

        async def backend(b) -> tuple[str, dict]:
            try:
                return b.id, await asyncio.wait_for(b.adapter.health(), timeout=4)
            except Exception as e:
                return b.id, {"_": {"ok": False, "detail": type(e).__name__}}

        results = await asyncio.gather(*(backend(b) for b in reg.enabled_backends if b.adapter))
        return {"backends": dict(results)}

    # ---- lesson actions every course has; an engine overrides what works differently
    async def lesson_view(self, lesson: Lesson, request: Request) -> dict:
        return lesson.public() | self.lesson_extras(lesson)

    async def answer(self, lesson: Lesson, req, request: Request) -> dict:
        out = await self.rt.answer(lesson, req)
        if out.get("correct") and lesson.kind in ("experiment", "incident"):
            self.rt.drills.record(lesson.id, request.state.user.display_name, req.question)
        return out

    async def setup_lesson(self, lesson: Lesson, request: Request) -> dict:
        if (lesson.meta.get("scenario") or {}) and self.settings.scenario_control == "admins" and request.state.user.role != "admin":
            raise HTTPException(403, "Only admins can change the shared scenario on this deployment.")
        return await self.rt.setup_lesson(lesson)

    async def start_activity(self, lesson: Lesson, user) -> dict:
        if not self.rt.registry.scenario():
            raise HTTPException(400, "No scenario is enabled for this course.")
        try:
            act = self.drills.start(lesson.kind, lesson.id, lesson.meta.get("title", lesson.id), user.display_name, lesson.meta.get(lesson.kind) or {})
        except RuntimeError as e:
            raise HTTPException(409, str(e))
        return act.public()

    # ---- the shared scenario and its drills
    @property
    def drills(self):
        return self.rt.drills

    async def scenario_state(self) -> dict:
        return await self.rt.scenario_state()

    async def set_chaos(self, service_id: str, req) -> dict:
        return await self.rt.set_chaos(service_id, req)

    async def set_load(self, req) -> dict:
        return await self.rt.set_load(req)

    async def reset_scenario(self) -> dict:
        return await self.rt.reset_scenario()

    def gameday(self) -> dict:
        return self.rt.gameday()

    async def runner_health(self) -> dict:
        if not self.settings.runner_url:
            return {"ok": True, "detail": "in-process", "mode": "local"}
        try:
            r = await self.http.get(self.settings.runner_url.rstrip("/") + "/healthz", timeout=2)
            return {"ok": r.status_code == 200, "detail": f"HTTP {r.status_code}", "mode": "remote"}
        except httpx.HTTPError as e:
            return {"ok": False, "detail": type(e).__name__, "mode": "remote"}

    def lesson_extras(self, lesson: Lesson) -> dict:
        """Extra fields for GET /api/lessons/... (e.g. the environment a run gets)."""
        return {"env": {}}

    # ---- runs
    store: Any = None

    async def start_run(self, lesson: Lesson, code: str, user) -> dict:
        raise HTTPException(400, "This lesson has nothing to run.")

    def find_run(self, run_id: str):
        return self.store.get(run_id) if self.store is not None else None

    def run_snapshot(self, run) -> dict:
        return run.snapshot()

    async def run_events(self, run, request: Request) -> StreamingResponse:
        raise HTTPException(404, "No event stream")


class StaticEngine(Engine):
    """Courses whose lessons are reading, quizzes, queries and verifications only."""

    name = "static"

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        from .otel import checks  # generic helpers: result, PASS, FAIL

        self.checks = checks


def sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


__all__ = ["Engine", "StaticEngine", "sse", "time"]
