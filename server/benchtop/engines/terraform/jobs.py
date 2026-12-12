"""Jobs: anything that runs in a workspace and streams output (run, setup, console, check).

One job per workspace runs at a time (Terraform would fight over state otherwise); others
wait their turn. Browsers follow a job over server-sent events.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable


@dataclass
class Job:
    id: str
    ws: str
    lesson: str
    kind: str  # run | setup | console | check | reset
    title: str
    created: float = field(default_factory=time.time)
    status: str = "queued"  # queued | running | grading | done | error
    output: list[dict] = field(default_factory=list)
    exit_code: int | None = None
    duration_ms: float | None = None
    checks: list[dict] = field(default_factory=list)
    observed: dict = field(default_factory=dict)  # what grading saw (plan summary, state, objects)
    error: str | None = None
    subscribers: list[asyncio.Queue] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "id": self.id, "ws": self.ws, "lesson": self.lesson, "kind": self.kind, "title": self.title, "created": self.created,
            "status": self.status, "exit_code": self.exit_code, "duration_ms": self.duration_ms, "checks": self.checks, "error": self.error,
        }

    def snapshot(self) -> dict:
        return self.summary() | {"output": self.output, "observed": self.observed}

    def emit(self, event: str, data: Any) -> None:
        for q in list(self.subscribers):
            q.put_nowait((event, data))

    def line(self, text: str, stream: str = "system") -> None:
        item = {"stream": stream, "text": text, "t": round((time.time() - self.created) * 1000)}
        self.output.append(item)
        if len(self.output) > 6000:
            del self.output[:1000]
        self.emit("output", item)

    def set(self, **kw: Any) -> None:
        for k, v in kw.items():
            setattr(self, k, v)
        self.emit("status", self.summary())


class Jobs:
    def __init__(self, keep: int = 300):
        self.jobs: OrderedDict[str, Job] = OrderedDict()
        self.keep = keep
        self.locks: dict[str, asyncio.Lock] = {}
        self.latest: dict[tuple[str, str], str] = {}  # (ws, lesson) -> last run job id
        self._tasks: set[asyncio.Task] = set()

    def lock(self, ws: str) -> asyncio.Lock:
        return self.locks.setdefault(ws, asyncio.Lock())

    def busy(self, ws: str) -> bool:
        return self.lock(ws).locked()

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def start(self, ws: str, lesson: str, kind: str, title: str, work: Callable[[Job], Awaitable[None]]) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], ws=ws, lesson=lesson, kind=kind, title=title)
        self.jobs[job.id] = job
        while len(self.jobs) > self.keep:
            self.jobs.popitem(last=False)
        if kind == "run":
            self.latest[(ws, lesson)] = job.id

        async def go() -> None:
            async with self.lock(ws):
                job.set(status="running")
                try:
                    await work(job)
                    if job.status not in ("error",):
                        job.set(status="done")
                except Exception as e:  # report, don't crash the lab
                    job.line(f"Lab error: {e}", "system")
                    job.set(status="error", error=str(e))
                finally:
                    job.emit("end", job.summary())

        task = asyncio.create_task(go())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    def last_run(self, ws: str, lesson: str) -> Job | None:
        jid = self.latest.get((ws, lesson))
        return self.jobs.get(jid) if jid else None
