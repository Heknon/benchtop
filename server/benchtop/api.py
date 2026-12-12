"""The Benchtop API: one FastAPI app serving every course.

The catalog loads each course from ``courses/<id>/`` (its ``course.yaml``,
lesson packs, backends, scenarios and ``paths.yaml``). Every live course gets a
``CourseRuntime`` (its shared scenario, drills, quizzes, graded queries) and an
engine for its technology (``otel``, ``rabbitmq``, ``static``), which owns code
runs, their checks and any routes that technology needs.

Lesson ids are ``<pack>/<slug>`` and pack ids are unique across courses, so
lesson routes need no course in the URL; everything shared per course lives
under ``/api/courses/<course>/``.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, auth, intellisense
from .catalog import Catalog, Course
from .config import Settings
from .course_runtime import AnswerRequest, ChaosRequest, CourseRuntime, LoadRequest, QueryRequest
from .db import create_db
from .engines import engine_class
from .engines.base import Engine
from .plugins import Lesson

log = logging.getLogger("benchtop.api")


class RunRequest(BaseModel):
    lesson: str
    code: str


class CodeAtRequest(BaseModel):
    code: str
    offset: int


def create_app(settings: Settings | None = None, catalog: Catalog | None = None) -> FastAPI:  # noqa: C901
    settings = settings or Settings()
    catalog = catalog or Catalog.load(settings.courses_dir, settings.courses or None)
    app = FastAPI(title=settings.title, version=__version__)
    app.state.settings = settings
    app.state.catalog = catalog
    http = httpx.AsyncClient(timeout=10.0)
    db = create_db(settings.database_url)
    app.state.db = db

    auth.install(app, settings, db, path_exists=lambda cid, pid: bool((c := catalog.courses.get(cid)) and c.path_by_id(pid)))

    # One runtime and one engine per live course.
    engines: dict[str, Engine] = {}
    for course in catalog.ordered():
        if not course.live:
            continue
        cls = engine_class(course.engine)
        rt = CourseRuntime(course, settings, http, checks=None)
        engine = cls(rt, app, db, http)
        rt.checks = engine.checks
        engines[course.id] = engine
    app.state.engines = engines
    for engine in engines.values():
        engine.install()

    @app.on_event("startup")
    async def _startup() -> None:
        asyncio.create_task(intellisense.warm_up())
        for engine in engines.values():
            asyncio.create_task(engine.rt.expire_faults())
            try:
                await engine.startup()
            except Exception:
                log.exception("engine %s for %s failed to start", engine.name, engine.course.id)

    @app.on_event("shutdown")
    async def _shutdown() -> None:
        for engine in engines.values():
            try:
                await engine.shutdown()
            except Exception:
                pass
        await http.aclose()
        await db.close()

    # ------------------------------------------------------------ lookups
    reload_seen: dict[str, float] = {}

    def maybe_reload(course: Course) -> None:
        if not settings.reload or time.monotonic() - reload_seen.get(course.id, 0) < 1:
            return
        reload_seen[course.id] = time.monotonic()
        catalog.reload(course)

    def course_or_404(course_id: str) -> Course:
        course = catalog.courses.get(course_id)
        if not course:
            raise HTTPException(404, f"No course {course_id}")
        return course

    def engine_or_404(course_id: str) -> Engine:
        course = course_or_404(course_id)
        engine = engines.get(course.id)
        if not engine:
            raise HTTPException(404, f"{course.title} is not open yet.")
        return engine

    def lesson_or_404(lesson_id: str) -> tuple[Engine, Lesson]:
        course = catalog.course_of(lesson_id)
        if course:
            maybe_reload(course)
        found = catalog.lesson(lesson_id)
        if not found or found[0].id not in engines:
            raise HTTPException(404, f"No lesson {lesson_id}")
        return engines[found[0].id], found[1]

    # ------------------------------------------------------------ catalog
    @app.get("/api/meta")
    async def meta() -> dict:
        """The site: its courses (with their recommended paths and hours), auth and capabilities."""
        return {
            "title": settings.title,
            "version": __version__,
            "auth": app.state.auth_mode,
            "signup": settings.signup,
            "runs_enabled": settings.runs_enabled,
            "runner": "remote" if settings.runner_url else "local",
            "intellisense": intellisense.available(),
            "scenario_control": settings.scenario_control,
            "courses": [c.summary() for c in catalog.ordered()],
            "errors": catalog.errors,
        }

    @app.get("/api/courses")
    async def courses() -> list[dict]:
        return [c.summary() for c in catalog.ordered()]

    @app.get("/api/courses/{course_id}")
    async def course_detail(course_id: str) -> dict:
        """A course: its outline (packs, modules, lessons), recommended paths, and engine details."""
        course = course_or_404(course_id)
        maybe_reload(course)
        engine = engines.get(course.id)
        return course.detail() | {"engine_meta": engine.meta() if engine else None}

    @app.get("/api/courses/{course_id}/paths")
    async def course_paths(course_id: str) -> list[dict]:
        course = course_or_404(course_id)
        maybe_reload(course)
        return [p.public(course.registry) for p in course.paths]

    @app.get("/api/courses/{course_id}/paths/{path_id}")
    async def course_path(course_id: str, path_id: str) -> dict:
        course = course_or_404(course_id)
        path = course.path_by_id(path_id)
        if not path:
            raise HTTPException(404, f"{course.title} has no path {path_id}")
        return path.public(course.registry)

    health_cache: dict = {"t": 0.0, "value": None}

    @app.get("/api/health")
    async def health() -> dict:
        if health_cache["value"] and time.monotonic() - health_cache["t"] < 3:
            return health_cache["value"]

        async def one(cid: str, engine: Engine) -> tuple[str, dict]:
            try:
                return cid, await asyncio.wait_for(engine.health(), timeout=8)
            except Exception as e:
                return cid, {"error": type(e).__name__}

        results = await asyncio.gather(*(one(cid, e) for cid, e in engines.items()))
        value = {"courses": dict(results)}
        health_cache.update(t=time.monotonic(), value=value)
        return value

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"ok": True, "courses": len(engines)}

    @app.get("/api/plugins")
    async def plugins() -> dict:
        """What each course loaded: backends, lesson packs, scenarios, and any load errors."""
        out = {}
        for course in catalog.ordered():
            reg = course.registry
            root = course.path
            rel = lambda path: str(path.relative_to(root)) if path.is_relative_to(root) else path.name  # noqa: E731
            engine = engines.get(course.id)
            out[course.id] = {
                "backends": [b.public() | {"path": rel(b.path)} for b in reg.backends.values()],
                "packs": [{"id": p.id, "title": p.manifest.get("title", p.id), "description": p.manifest.get("description", ""),
                           "lessons": len(p.lessons), "path": rel(p.path), "requires": p.manifest.get("requires", {})} for p in reg.packs.values()],
                "scenarios": [s.public() | {"path": rel(s.path)} for s in reg.scenarios.values()],
                "check_types": sorted(engine.checks.CHECKS) if engine and getattr(engine, "checks", None) else [],
                "errors": course.errors,
            }
        return {"courses": out, "errors": catalog.errors}

    # ------------------------------------------------------------ lessons
    @app.get("/api/lessons/{pack}/{slug}")
    async def lesson(pack: str, slug: str) -> dict:
        engine, lesson = lesson_or_404(f"{pack}/{slug}")
        return lesson.public() | engine.lesson_extras(lesson) | {"course": engine.course.id, "engine": engine.name}

    @app.post("/api/lessons/{pack}/{slug}/answer")
    async def answer(pack: str, slug: str, req: AnswerRequest, request: Request) -> dict:
        engine, lesson = lesson_or_404(f"{pack}/{slug}")
        out = await engine.rt.answer(lesson, req)
        if out.get("correct") and lesson.kind in ("experiment", "incident"):
            engine.rt.drills.record(lesson.id, request.state.user.display_name, req.question)
        return out

    @app.post("/api/lessons/{pack}/{slug}/verify")
    async def verify(pack: str, slug: str) -> dict:
        engine, lesson = lesson_or_404(f"{pack}/{slug}")
        return await engine.rt.verify(lesson)

    @app.post("/api/lessons/{pack}/{slug}/setup")
    async def setup_lesson(pack: str, slug: str, request: Request) -> dict:
        engine, lesson = lesson_or_404(f"{pack}/{slug}")
        if (lesson.meta.get("scenario") or {}) and settings.scenario_control == "admins" and request.state.user.role != "admin":
            raise HTTPException(403, "Only admins can change the shared scenario on this deployment.")
        return await engine.rt.setup_lesson(lesson)

    @app.post("/api/lessons/{pack}/{slug}/start")
    async def start_activity(pack: str, slug: str, request: Request) -> dict:
        engine, lesson = lesson_or_404(f"{pack}/{slug}")
        if lesson.kind not in ("experiment", "incident"):
            raise HTTPException(400, "This lesson has nothing to start.")
        user = request.state.user
        if settings.scenario_control == "admins" and user.role != "admin":
            raise HTTPException(403, "On this deployment, only admins start experiments and incidents.")
        if not engine.rt.registry.scenario():
            raise HTTPException(400, "No scenario is enabled for this course.")
        try:
            act = engine.rt.drills.start(lesson.kind, lesson.id, lesson.meta.get("title", lesson.id), user.display_name, lesson.meta.get(lesson.kind) or {})
        except RuntimeError as e:
            raise HTTPException(409, str(e))
        return act.public()

    # ------------------------------------------------------------ code runs
    @app.post("/api/runs")
    async def create_run(req: RunRequest, request: Request) -> dict:
        if not settings.runs_enabled:
            raise HTTPException(403, "Code execution is disabled on this deployment.")
        engine, lesson = lesson_or_404(req.lesson)
        if len(req.code) > 100_000:
            raise HTTPException(413, "Code is too large.")
        user = request.state.user
        if app.state.auth_mode != "open" and any(getattr(e, "active_for", lambda _: False)(user.id) for e in engines.values()):
            raise HTTPException(429, "Your previous run is still going. Wait for it to finish.")
        return await engine.start_run(lesson, req.code, user) | {"course": engine.course.id}

    def own_run(run_id: str, request: Request):
        user = getattr(request.state, "user", None)
        for engine in engines.values():
            run = engine.find_run(run_id)
            if run is not None:
                if user and run.user_id not in (None, user.id) and user.role != "admin":
                    break
                return engine, run
        raise HTTPException(404, "Unknown run")

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str, request: Request) -> dict:
        engine, run = own_run(run_id, request)
        return engine.run_snapshot(run)

    @app.get("/api/runs/{run_id}/events")
    async def run_events(run_id: str, request: Request):
        engine, run = own_run(run_id, request)
        return await engine.run_events(run, request)

    # ------------------------------------------------------------ backends
    @app.post("/api/query")
    async def query(req: QueryRequest) -> dict:
        """Run a query against one of a course's backends; graded when it belongs to a lesson."""
        lesson = None
        if req.lesson:
            engine, lesson = lesson_or_404(req.lesson)
        elif req.course:
            engine = engine_or_404(req.course)
        else:
            raise HTTPException(400, "Say which course (or lesson) this query is for.")
        return await engine.rt.query(req, lesson)

    @app.api_route("/api/courses/{course_id}/proxy/{backend_id}/{path:path}", methods=["GET", "POST"])
    async def proxy(course_id: str, backend_id: str, path: str, request: Request) -> Response:
        """Read-only passthrough declared by a backend's ``proxy`` manifest block."""
        b = engine_or_404(course_id).rt.backend_or_404(backend_id)
        spec = b.manifest.get("proxy") or {}
        if not spec or not any(path.startswith(prefix) for prefix in spec.get("allow", [])):
            raise HTTPException(403, "Path not allowed by the plugin's proxy rules")
        target = b.settings.get(spec.get("target", ""), "").rstrip("/")
        body = await request.body() if request.method == "POST" else None
        try:
            r = await http.request(request.method, f"{target}/{path}", params=dict(request.query_params), content=body,
                                   headers={"content-type": request.headers.get("content-type", "")} if body else None, timeout=8)
        except httpx.HTTPError as e:
            raise HTTPException(502, f"{b.title} unreachable: {type(e).__name__}")
        return Response(content=r.content, status_code=r.status_code, media_type=r.headers.get("content-type"))

    @app.get("/api/courses/{course_id}/suggest/{backend_id}")
    async def suggest(course_id: str, backend_id: str, language: str, kind: str = "metric", prefix: str = "") -> list[str]:
        b = engine_or_404(course_id).rt.backend_or_404(backend_id)
        return await b.adapter.suggest(language, kind, prefix)

    # ------------------------------------------------------------ the shared scenario, per course
    @app.get("/api/courses/{course_id}/scenario")
    async def scenario_state(course_id: str) -> dict:
        return await engine_or_404(course_id).rt.scenario_state()

    @app.post("/api/courses/{course_id}/scenario/services/{service_id}/chaos")
    async def set_chaos(course_id: str, service_id: str, req: ChaosRequest) -> dict:
        return await engine_or_404(course_id).rt.set_chaos(service_id, req)

    @app.post("/api/courses/{course_id}/scenario/load")
    async def set_load(course_id: str, req: LoadRequest) -> dict:
        return await engine_or_404(course_id).rt.set_load(req)

    @app.post("/api/courses/{course_id}/scenario/reset")
    async def reset_scenario(course_id: str) -> dict:
        return await engine_or_404(course_id).rt.reset_scenario()

    @app.get("/api/courses/{course_id}/activity")
    async def activity(course_id: str, lesson: str | None = None) -> dict:
        drills = engine_or_404(course_id).rt.drills
        last = drills.last.get(lesson) if lesson else None
        return {"current": drills.state(), "last": last.public() if last and last is not drills.current else None}

    @app.post("/api/courses/{course_id}/activity/stop")
    async def stop_activity(course_id: str, request: Request) -> dict:
        drills = engine_or_404(course_id).rt.drills
        user = request.state.user
        cur = drills.current
        if cur and cur.status == "running" and cur.by != user.display_name and user.role != "admin":
            raise HTTPException(403, f"Only {cur.by} or an admin can stop this.")
        await drills.stop(f"Stopped by {user.display_name}")
        return {"ok": True}

    @app.get("/api/admin/gameday")
    async def gameday(course: str | None = None) -> dict:
        """The facilitator's view of running drills: every course, or one."""
        picked = [engine_or_404(course)] if course else list(engines.values())
        return {"courses": [e.rt.gameday() for e in picked]}

    # ------------------------------------------------------------ editor intelligence
    @app.post("/api/code/complete")
    async def code_complete(req: CodeAtRequest) -> dict:
        return await intellisense.complete(req.code, req.offset)

    @app.post("/api/code/signature")
    async def code_signature(req: CodeAtRequest) -> dict:
        return {"signature": await intellisense.signatures(req.code, req.offset)}

    @app.post("/api/code/hover")
    async def code_hover(req: CodeAtRequest) -> dict:
        return {"hover": await intellisense.hover(req.code, req.offset)}

    # ------------------------------------------------------------ the web UI
    static: Path = settings.static_dir
    if (static / "index.html").exists():
        if (static / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            if path.startswith(("api/", "tap/", "ledger/")):
                raise HTTPException(404)
            candidate = static / path
            if path and candidate.is_file() and static.resolve() in candidate.resolve().parents:
                return FileResponse(candidate)
            return FileResponse(static / "index.html", headers={"Cache-Control": "no-cache"})

    return app
