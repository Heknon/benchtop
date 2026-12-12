"""In-memory runs for the Kafka engine.

A run owns a SCRAM user ``run-<id>``, and every topic, consumer group and
transactional id whose name starts with ``run-<id>.`` (prefixed ACLs). It also
collects what the checks read besides the cluster: the program's output, rows it
wrote to the lab sink, librdkafka statistics it emitted, and the membership
history of the groups the lesson watches.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

MAX_RUNS = 80
MAX_SINK = 20000
MAX_STATS = 400


@dataclass
class Run:
    id: str
    lesson: str
    code: str
    user_id: str | None = None
    created: float = field(default_factory=time.time)
    status: str = "queued"  # queued | running | collecting | done | error
    exit_code: int | None = None
    exit_codes: list[int] = field(default_factory=list)  # one per program start (restarts, instances)
    duration_ms: float | None = None
    output: list[dict] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    password: str = ""
    token: str = field(default_factory=lambda: uuid.uuid4().hex)  # the run's capability for the sink endpoint
    topics: dict[str, str] = field(default_factory=dict)  # lesson name -> real topic name
    groups: dict[str, str] = field(default_factory=dict)  # lesson name -> real group id
    seeded: dict[str, Any] = field(default_factory=dict)  # what setup created or chose (per-run answers)
    sink: list[dict] = field(default_factory=list)  # rows the program wrote through kafkalab.sink()
    stats: list[dict] = field(default_factory=list)  # librdkafka statistics the program's clients emitted
    history: dict[str, list[dict]] = field(default_factory=dict)  # group -> membership snapshots during the run
    connectors: list[str] = field(default_factory=list)
    started_at: float | None = None
    ended_at: float | None = None
    cluster_view: dict = field(default_factory=dict)  # topics, offsets and groups after the run (for the UI)
    started_mono: float = field(default_factory=time.monotonic)
    _listeners: list[asyncio.Queue] = field(default_factory=list)

    @property
    def user(self) -> str:
        return f"run-{self.id}"

    @property
    def prefix(self) -> str:
        return f"run-{self.id}."

    def topic(self, name: str | None) -> str:
        if not name:
            return next(iter(self.topics.values()), f"{self.prefix}events")
        if name.startswith(self.prefix) or name.startswith("_"):
            return name
        return self.topics.get(name, f"{self.prefix}{name}")

    def group(self, name: str | None) -> str:
        if not name:
            return next(iter(self.groups.values()), f"{self.prefix}app")
        if name.startswith(self.prefix):
            return name
        return self.groups.get(name, f"{self.prefix}{name}")

    def short(self, name: str) -> str:
        return name[len(self.prefix):] if name.startswith(self.prefix) else name

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._listeners.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._listeners:
            self._listeners.remove(q)

    def emit(self, kind: str, data: Any = None) -> None:
        for q in list(self._listeners):
            q.put_nowait((kind, data))

    def ms(self) -> float:
        return round((time.monotonic() - self.started_mono) * 1000, 1)

    def summary(self) -> dict:
        return {
            "id": self.id,
            "lesson": self.lesson,
            "created": self.created,
            "status": self.status,
            "exit_code": self.exit_code,
            "duration_ms": self.duration_ms,
            "topics": list(self.topics.values()),
            "sink_rows": len(self.sink),
            "checks": self.checks,
        }

    def full(self) -> dict:
        return self.summary() | {"output": self.output, "cluster": self.cluster_view, "sink": self.sink[-200:], "history": self.history_view()}

    def history_view(self) -> dict:
        out = {}
        for g, snaps in self.history.items():
            out[self.short(g)] = [{"t": s["t"], "state": s["state"], "members": len(s["members"]),
                                   "assignment": {m["client_id"] or m["id"][-6:]: [f"{self.short(t)}-{p}" for t, p in m["assignment"]] for m in s["members"]}}
                                  for s in snaps[-60:]]
        return out


class Store:
    def __init__(self) -> None:
        self.runs: "OrderedDict[str, Run]" = OrderedDict()

    def create(self, lesson: str, code: str, user_id: str | None = None) -> Run:
        run = Run(id=uuid.uuid4().hex[:10], lesson=lesson, code=code, user_id=user_id)
        self.runs[run.id] = run
        while len(self.runs) > MAX_RUNS:
            self.runs.popitem(last=False)
        return run

    def get(self, run_id: str) -> Run | None:
        return self.runs.get(run_id)

    def by_token(self, token: str) -> Run | None:
        return next((r for r in self.runs.values() if r.token == token), None)

    def active_for(self, user_id: str | None) -> Run | None:
        return next((r for r in self.runs.values() if r.user_id == user_id and r.status in ("queued", "running", "collecting")), None)
