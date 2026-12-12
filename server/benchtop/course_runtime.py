"""What every live course has, whatever its engine: a shared scenario that lessons
break, experiments and incidents on it, backend queries graded against reference
answers, quizzes, and backend verifications.

Both original labs carried their own copy of this; here it is one class, created
once per course, so a fault injected in the RabbitMQ pipeline never touches the
observability shop and each course runs its own game day.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from typing import Any

import httpx
from fastapi import HTTPException
from pydantic import BaseModel

from . import auth
from .catalog import Course
from .config import Settings
from .drills import Drills, scalar
from .plugins import Lesson

log = logging.getLogger("benchtop.course")


class QueryRequest(BaseModel):
    backend: str
    language: str
    query: str
    lesson: str | None = None
    course: str | None = None
    range_s: int = 900


class AnswerRequest(BaseModel):
    question: str
    answer: str | list[str]


class ChaosRequest(BaseModel):
    """Fault settings, passed through to the scenario service (each scenario defines its own)."""

    model_config = {"extra": "allow"}
    latency_ms: int | None = None
    error_rate: float | None = None


class LoadRequest(BaseModel):
    rps: float


_NUMBER_WORDS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}


def _clean(text: str) -> str:
    return " ".join(str(text).strip().strip("`'\"").replace("`", "").lower().split())


def _first_number(text: str) -> float | None:
    t = _clean(text)
    m = re.search(r"-?(\d+(?:\.\d*)?|\.\d+)\s*(%?)", t)
    if m:
        v = float(m.group(1))
        return v / 100 if m.group(2) else v
    for word in re.findall(r"[a-z]+", t):
        if word in _NUMBER_WORDS:
            return float(_NUMBER_WORDS[word])
    return None


def free_text_matches(given: object, expected: object) -> bool:
    """A typed answer: case, spacing, quotes and backticks don't matter. If the
    expected answer is a number, any way of writing it counts: "503",
    "HTTP 503", "four", ".4", "0.40", "40%" (for 0.4 or 40)."""
    if isinstance(given, list):
        given = " ".join(map(str, given))
    if _clean(given) == _clean(expected):
        return True
    try:
        want = float(str(expected).strip().rstrip("%"))
    except ValueError:
        return False
    got = _first_number(str(given))
    if got is None:
        return False
    return any(abs(g - want) <= 1e-9 * max(1.0, abs(want)) for g in (got, got * 100))


class CourseRuntime:
    def __init__(self, course: Course, settings: Settings, http: httpx.AsyncClient, checks):
        self.course = course
        self.settings = settings
        self.http = http
        self.checks = checks  # the engine's check module (result, PASS, FAIL, ...)
        spec = course.manifest.get("scenario") or {}
        self.reset_loadgen = bool(spec.get("reset_loadgen", False))
        self.default_rps = float(spec.get("default_rps", 2))
        self.max_rps = float(spec.get("max_rps", 50))
        # Who changed the shared scenario, and when lesson-applied faults expire.
        self.scenario_changes: dict[str, dict] = {}
        self.drills = Drills(self._apply, self._load, self._reset, self._query)

    @property
    def id(self) -> str:
        return self.course.id

    @property
    def registry(self):
        return self.course.registry

    # ------------------------------------------------------------ backends & queries
    def backend_or_404(self, backend_id: str):
        b = self.registry.backends.get(backend_id)
        if not b or not b.enabled or not b.adapter:
            raise HTTPException(404, f"Backend {backend_id} is not enabled for {self.course.title}")
        return b

    async def query(self, req: QueryRequest, lesson: Lesson | None) -> dict:
        b = self.backend_or_404(req.backend)
        at_ms = int(time.time() * 1000)
        res = await b.adapter.query(req.language, req.query, at_ms=at_ms, range_s=req.range_s)
        if res is None:
            raise HTTPException(400, f"{b.title} does not support {req.language}")
        out = {"result": res.to_dict(), "checks": []}
        if lesson and not res.error:
            for c in lesson.checks():
                if c["type"] == "query":
                    out["checks"].append(await self.grade_query(c, b, req, res, at_ms))
        return out

    async def grade_query(self, c: dict, b, req: QueryRequest, res, at_ms: int) -> dict:  # noqa: C901
        checks = self.checks
        must = c.get("must_include", [])
        missing = [m for m in must if m.lower() not in req.query.lower()]
        if missing:
            return checks.result(c, checks.FAIL, f"Your query should use {', '.join(f'`{m}`' for m in missing)}.")
        # Required shapes that may be written several ways, e.g. rate( or increase(.
        for need in c.get("must_match", []):
            if not re.search(need["pattern"], req.query, re.I | re.S):
                return checks.result(c, checks.FAIL, need["message"])
        # Known wrong approaches that can land within tolerance of the right number.
        for mistake in c.get("mistakes", []):
            if re.search(mistake["pattern"], req.query, re.I | re.S):
                return checks.result(c, checks.FAIL, mistake["message"])
        expect = c.get("expect", {})
        if "rows" in expect:
            ok, need = checks._count_ok(len(res.rows), expect["rows"])
            if not ok:
                return checks.result(c, checks.FAIL, f"Got {len(res.rows)} row(s), expected {need}. {c.get('hint', '')}".strip())
        for col in expect.get("columns", []):
            if col not in res.columns:
                return checks.result(c, checks.FAIL, f"Result has no `{col}` column (columns: {', '.join(res.columns) or 'none'}).")
        if expect.get("top") or "value" in expect:
            vcol = res.columns.index("value") if "value" in res.columns else len(res.columns) - 1
            numeric = [r for r in res.rows if isinstance(r[vcol], (int, float))]
            if not numeric:
                return checks.result(c, checks.FAIL, "The query returned no numbers.")
            top = max(numeric, key=lambda r: r[vcol])
            for label, want in (expect.get("top") or {}).items():
                if label not in res.columns:
                    return checks.result(c, checks.FAIL, f"Group by `{label}` so the answer shows which one stands out.")
                got = top[res.columns.index(label)]
                if str(got) != str(want):
                    return checks.result(c, checks.FAIL, f"Your query points at `{label}={got}`. " + c.get("hint", "Look again."))
            if "value" in expect and not checks._value_matches(top[vcol], expect["value"]):
                return checks.result(c, checks.FAIL, f"Your query returns {top[vcol]:.3g}. " + c.get("hint", "That doesn't show the problem yet."))
        if c.get("reference"):
            ref = await b.adapter.query(c.get("language", req.language), c["reference"], at_ms=at_ms, range_s=req.range_s)
            if ref is None or ref.error:
                return checks.result(c, checks.FAIL, "The reference query failed; is there data yet? Check the scenario traffic is running.")
            same, why = compare_results(res, ref, c)
            # Equivalent forms a backend computes slightly differently, at the same instant.
            for alt_q in c.get("alternatives", []) if not same else []:
                alt = await b.adapter.query(c.get("language", req.language), alt_q, at_ms=at_ms, range_s=req.range_s)
                if alt is not None and not alt.error and compare_results(res, alt, c)[0]:
                    same = True
                    break
            if not same:
                return checks.result(c, checks.FAIL, why + (f" {c['hint']}" if c.get("hint") else ""))
        return checks.result(c, checks.PASS, c.get("success", "Your query returns the right answer."))

    # ------------------------------------------------------------ quizzes
    async def answer(self, lesson: Lesson, req: AnswerRequest) -> dict:  # noqa: C901
        drills = self.drills
        questions = (lesson.meta.get("quiz") or {}).get("questions", [])
        for i, q in enumerate(questions):
            if q.get("id", f"q{i}") != req.question:
                continue
            kind = q.get("kind")
            given = req.answer if isinstance(req.answer, str) else (req.answer[0] if req.answer else "")
            if kind == "time":
                act = drills.last.get(lesson.id)
                if not act or act.fault_started is None:
                    return {"correct": False, "explanation": "Start the incident and let it run first."}
                try:
                    picked = float(given) / 1000
                except (TypeError, ValueError):
                    return {"correct": False, "explanation": "Enter a time."}
                off = picked - act.fault_started
                if abs(off) <= float(q.get("tolerance_s", 60)):
                    return {"correct": True, "explanation": q.get("explanation", f"It started at {time.strftime('%H:%M:%S', time.localtime(act.fault_started))}.")}
                return {"correct": False, "explanation": f"Too {'late' if off > 0 else 'early'}. " + q.get("hint", "Look for where the line first leaves its usual band.")}
            if kind == "ratio":
                # Graded against this run's own samples: mean over one window divided by mean over another.
                act = drills.last.get(lesson.id)
                if not act or act.status == "running":
                    return {"correct": False, "explanation": "Run the experiment to the end first."}

                def mean(w: list) -> float | None:
                    vals = [v for t, v in act.samples if act.started + w[0] <= t / 1000 <= act.started + w[1]]
                    return sum(vals) / len(vals) if vals else None

                num, den = mean(q["numerator"]), mean(q["denominator"])
                if num is None or not den:
                    return {"correct": False, "explanation": "This run has no samples in the windows the question compares. Run it again."}
                ratio = num / den
                right = next((o for o in q["options"] if float(o.get("min", float("-inf"))) <= ratio < float(o.get("max", float("inf")))), None)
                ok = right is not None and right["id"] == str(given)
                measured = f"This run measured {ratio:.2f}× ({num:.4g} vs {den:.4g})."
                return {"correct": ok, "explanation": (q.get("explanation", "") + " " + measured).strip() if ok else measured + " " + q.get("hint", "Read the chart again.")}
            if kind == "value":
                # Graded against this run's own samples: the mean over one window, placed in a band.
                act = drills.last.get(lesson.id)
                if not act or act.status == "running":
                    return {"correct": False, "explanation": "Run the experiment to the end first."}
                w = q.get("window", [0, 1e9])
                vals = [v for t, v in act.samples if act.started + w[0] <= t / 1000 <= act.started + w[1]]
                if not vals:
                    return {"correct": False, "explanation": "This run has no samples in the window the question reads. Run it again."}
                value = sum(vals) / len(vals)
                right = next((o for o in q["options"] if float(o.get("min", float("-inf"))) <= value < float(o.get("max", float("inf")))), None)
                ok = right is not None and right["id"] == str(given)
                measured = f"This run measured {value:.4g}{q.get('unit', '')}."
                return {"correct": ok, "explanation": (q.get("explanation", "") + " " + measured).strip() if ok else measured + " " + q.get("hint", "Read the chart again.")}
            if kind == "outcome":
                act = drills.last.get(lesson.id)
                if not act or act.status == "running":
                    return {"correct": False, "explanation": "Run the experiment to the end first."}
                if act.status == "stopped":
                    return {"correct": False, "explanation": "The run was stopped early. Run it again to the end."}
                actual = "aborted" if act.status == "aborted" else "held" if act.hypothesis_held else "rejected"
                ok = str(given) == actual
                return {"correct": ok, "explanation": q.get("explanation", "") if ok else "Look at the chart again: compare the line to the limit during the fault window."}
            if kind == "query":
                b = self.backend_or_404(q.get("backend", "victoriametrics"))
                learner_q = req.answer if isinstance(req.answer, str) else " ".join(req.answer)
                at_ms = int(time.time() * 1000)
                res = await b.adapter.query(q.get("language", "metricsql"), learner_q, at_ms=at_ms, range_s=900)
                if res is None or res.error:
                    return {"correct": False, "explanation": f"The query failed: {res.error if res else 'unsupported'}"}
                check = {"id": q.get("id"), "type": "query", "title": q.get("prompt", "")} | {
                    k: q[k] for k in ("reference", "alternatives", "must_include", "must_match", "mistakes", "expect", "tolerance", "value_columns", "ignore_columns", "hint") if k in q
                }
                graded = await self.grade_query(check, b, QueryRequest(backend=b.id, language=q.get("language", "metricsql"), query=learner_q), res, at_ms)
                ok = graded["status"] == self.checks.PASS
                return {"correct": ok, "explanation": q.get("explanation", "That query shows it.") if ok else graded["detail"]}
            expected = q["answer"]
            if isinstance(expected, list):
                correct = sorted(map(str, expected)) == sorted(map(str, req.answer if isinstance(req.answer, list) else [req.answer]))
            else:
                correct = any(free_text_matches(req.answer, a) for a in [expected] + list(q.get("accept", [])))
            return {"correct": correct, "explanation": q.get("explanation", "") if correct else q.get("hint", "Not quite. Look again.")}
        raise HTTPException(404, "Unknown question")

    async def verify(self, lesson: Lesson) -> dict:
        checks = self.checks
        out = []
        for c in lesson.checks():
            if c["type"] != "backend":
                continue
            b = self.registry.backends.get(c.get("backend", ""))
            if not b or not b.enabled or not b.adapter:
                out.append(checks.result(c, checks.FAIL, f"The `{c.get('backend')}` backend isn't enabled."))
                continue
            try:
                v = await b.adapter.verify(c, {"lesson": lesson.id})
            except Exception as e:
                out.append(checks.result(c, checks.FAIL, f"Could not verify: {type(e).__name__}"))
                continue
            if v is None:
                out.append(checks.result(c, checks.FAIL, f"{b.title} can't verify `{c.get('verify')}`."))
            else:
                out.append(checks.result(c, checks.PASS if v.passed else checks.FAIL, v.detail))
        return {"checks": out}

    # ------------------------------------------------------------ the shared scenario
    def scenario_or_404(self):
        s = self.registry.scenario()
        if not s:
            raise HTTPException(404, f"{self.course.title} has no scenario")
        return s

    async def scenario_state(self) -> dict:
        s = self.scenario_or_404()

        async def one(svc: dict) -> dict:
            base = {k: v for k, v in svc.items() if k != "url"}
            try:
                r = await self.http.get(svc["url"].rstrip("/") + "/_stats", timeout=1.5)
                return base | {"online": r.status_code == 200, "stats": r.json() if r.status_code == 200 else None}
            except (httpx.HTTPError, ValueError):
                return base | {"online": False, "stats": None}

        services = await asyncio.gather(*(one(svc) for svc in s.services()))
        for svc in services:
            if svc["id"] in self.scenario_changes:
                svc["changed"] = self.scenario_changes[svc["id"]]
        return s.public() | {"services": services, "course": self.id}

    async def set_chaos(self, service_id: str, req: ChaosRequest, ttl_s: float | None = None) -> dict:
        s = self.scenario_or_404()
        svc = next((x for x in s.services() if x["id"] == service_id), None)
        if not svc:
            raise HTTPException(404, "Unknown service")
        try:
            r = await self.http.post(svc["url"].rstrip("/") + "/_chaos", json=req.model_dump(exclude_none=True), timeout=60)
        except httpx.HTTPError as e:
            raise HTTPException(502, f"{service_id} is unreachable: {type(e).__name__}")
        if r.status_code != 200:
            raise HTTPException(502, f"{service_id} rejected the change (HTTP {r.status_code}).")
        state = r.json()
        user = auth.current_user.get()
        active = bool(state.get("active", state.get("latency_ms") or state.get("error_rate")))
        if active:
            self.scenario_changes[service_id] = {"by": user.display_name if user else "lab", "at": time.time(), "expires": time.time() + ttl_s if ttl_s else None}
        else:
            self.scenario_changes.pop(service_id, None)
        return state

    async def set_load(self, req: LoadRequest) -> dict:
        s = self.scenario_or_404()
        gen = next((x for x in s.services() if x["role"] == "loadgen"), None)
        if not gen:
            raise HTTPException(404, "Scenario has no load generator")
        try:
            r = await self.http.post(gen["url"].rstrip("/") + "/_load", json={"rps": max(0.0, min(req.rps, self.max_rps))})
            return r.json()
        except httpx.HTTPError as e:
            raise HTTPException(502, f"Load generator unreachable: {type(e).__name__}")

    async def reset_scenario(self) -> dict:
        s = self.scenario_or_404()
        self.scenario_changes.clear()
        for svc in s.services():
            if svc["role"] == "loadgen" and not self.reset_loadgen:
                continue
            try:
                await self.http.post(svc["url"].rstrip("/") + "/_chaos", json={"reset": True}, timeout=120)
            except httpx.HTTPError as e:
                log.warning("%s: could not reset %s: %s", self.id, svc["id"], e)
        return {"ok": True}

    async def expire_faults(self) -> None:
        """Clear faults that lessons injected once their time is up, so a shared lab heals itself."""
        while True:
            await asyncio.sleep(10)
            now = time.time()
            for service_id, change in list(self.scenario_changes.items()):
                if change.get("expires") and change["expires"] < now:
                    try:
                        await self.set_chaos(service_id, ChaosRequest(reset=True))
                        log.info("%s: fault on %s expired", self.id, service_id)
                    except HTTPException:
                        self.scenario_changes.pop(service_id, None)

    async def setup_lesson(self, lesson: Lesson) -> dict:
        """Apply the scenario state a lesson needs (e.g. inject a fault to investigate)."""
        spec = lesson.meta.get("scenario") or {}
        if not self.registry.scenario() or not spec:
            return {"applied": []}
        applied = []
        if spec.get("reset", True):
            await self.reset_scenario()
        for service_id, chaos in (spec.get("chaos") or {}).items():
            try:
                await self.set_chaos(service_id, ChaosRequest(**chaos), ttl_s=self.settings.fault_ttl_s)
                applied.append(service_id)
            except HTTPException:
                pass
        if "load" in spec:
            try:
                await self.set_load(LoadRequest(rps=spec["load"]))
            except HTTPException:
                pass
        return {"applied": applied}

    # ------------------------------------------------------------ drills (experiments & incidents)
    async def _apply(self, faults: dict[str, dict]) -> None:
        for service_id, settings_ in faults.items():
            try:
                await self.set_chaos(service_id, ChaosRequest(**settings_))
            except HTTPException as e:
                log.warning("%s: could not apply fault to %s: %s", self.id, service_id, e.detail)

    async def _load(self, rps: float) -> None:
        try:
            await self.set_load(LoadRequest(rps=rps))
        except HTTPException:
            pass

    async def _reset(self) -> None:
        try:
            await self.reset_scenario()
            await self._load(self.default_rps)
        except HTTPException:
            pass

    async def _query(self, backend_id: str, language: str, q: str) -> float | None:
        b = self.registry.backends.get(backend_id)
        if not b or not b.enabled or not b.adapter:
            return None
        try:
            return scalar(await b.adapter.query(language, q, range_s=60))
        except Exception:
            return None

    def gameday(self) -> dict:
        act = self.drills.current
        lesson_id = act.lesson if act else None
        lesson = self.registry.lesson(lesson_id) if lesson_id else None
        questions = [{"id": q.get("id", f"q{i}"), "prompt": q.get("prompt", "")} for i, q in enumerate(((lesson.meta.get("quiz") or {}).get("questions", [])) if lesson else [])]
        return {"course": self.id, "activity": act.public(reveal=True) if act else None, "questions": questions, "board": self.drills.board(lesson_id) if lesson_id else {}}


def compare_results(res, ref, c: dict) -> tuple[bool, str]:
    tol = float(c.get("tolerance", 0.02))
    ignore = set(c.get("ignore_columns", []))

    def norm(r) -> dict[tuple, list[float]]:
        idx = [i for i, col in enumerate(r.columns) if col not in ignore]
        value_cols = [i for i in idx if r.columns[i] in ("value",) or r.columns[i] in c.get("value_columns", [])]
        key_cols = [i for i in idx if i not in value_cols]
        out: dict[tuple, list[float]] = {}
        for row in r.rows:
            key = tuple(str(row[i]) for i in key_cols)
            vals = []
            for i in value_cols:
                try:
                    vals.append(float(row[i]))
                except (TypeError, ValueError):
                    vals.append(math.nan)
            out[key] = vals
        return out

    a, b_ = norm(res), norm(ref)
    if len(a) != len(b_):
        return False, f"Your query returns {len(a)} row(s); the expected answer has {len(b_)}."
    if set(a) != set(b_):
        return False, "The rows (label sets) differ from the expected answer. Check your grouping."
    for k, vals in a.items():
        for x, y in zip(vals, b_[k]):
            if math.isnan(x) and math.isnan(y):
                continue
            if not math.isclose(x, y, rel_tol=tol, abs_tol=1e-9):
                return False, f"Values differ (got {x:.4g}, expected {y:.4g})."
    return True, ""

