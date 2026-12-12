"""In-memory runs for the S3 engine.

A run owns RGW users ``run-<id>`` (and ``run-<id>-peer``, IAM users in its own
account), buckets ``run-<id>-<name>``, and the tap records of its keys.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from .tap import MAX_RECORDS, summarize

MAX_RUNS = 80


@dataclass
class Identity:
    name: str  # owner, peer, account-root, iam:<user>
    uid: str
    access_key: str
    secret_key: str
    account_id: str | None = None


@dataclass
class Run:
    id: str
    lesson: str
    code: str
    user_id: str | None = None
    created: float = field(default_factory=time.time)
    status: str = "queued"  # queued | running | collecting | done | error
    exit_code: int | None = None
    duration_ms: float | None = None
    output: list[dict] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    identities: dict[str, Identity] = field(default_factory=dict)
    account_id: str | None = None
    buckets: dict[str, str] = field(default_factory=dict)  # lesson name -> real bucket name
    seeded: dict[str, Any] = field(default_factory=dict)  # what setup created (version ids, keys)
    records: list[dict] = field(default_factory=list)  # tap records of the run's keys
    webhook: list[dict] = field(default_factory=list)  # notification deliveries
    started_at: float | None = None  # wall clock when the program started
    ended_at: float | None = None
    store_view: dict = field(default_factory=dict)  # what the run left in its buckets (for the UI)
    started_mono: float = field(default_factory=time.monotonic)
    _listeners: list[asyncio.Queue] = field(default_factory=list)

    @property
    def prefix(self) -> str:
        return f"run-{self.id}-"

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

    def add_record(self, rec: dict) -> None:
        if len(self.records) < MAX_RECORDS:
            self.records.append(rec)
            self.emit("requests")

    def program_records(self) -> list[dict]:
        """Requests the program made (not the ones checks made afterwards with a printed URL)."""
        end = (self.ended_at or time.time()) + 0.5
        return [r for r in self.records if r["t0"] <= end]

    def requests_view(self, limit: int = 400) -> dict:
        recs = self.program_records()
        t0 = self.started_at or (recs[0]["t0"] if recs else time.time())
        rows = [{"t": round((r["t0"] - t0) * 1000), "ms": round(((r.get("t1") or r["t0"]) - r["t0"]) * 1000, 1), "op": r["op"], "bucket": r["bucket"], "key": r["key"],
                 "status": r["status"], "identity": r["identity"], "in": r["bytes_in"], "out": r["bytes_out"], "range": r.get("range"), "injected": r.get("injected", False)}
                for r in recs[-limit:]]
        return summarize(recs) | {"rows": rows, "truncated": max(0, len(recs) - limit)}

    def summary(self) -> dict:
        return {
            "id": self.id,
            "lesson": self.lesson,
            "created": self.created,
            "status": self.status,
            "exit_code": self.exit_code,
            "duration_ms": self.duration_ms,
            "buckets": list(self.buckets.values()),
            "counts": summarize(self.program_records()),
            "checks": self.checks,
        }

    def full(self) -> dict:
        return self.summary() | {"output": self.output, "requests": self.requests_view(), "store": self.store_view}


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

    def active_for(self, user_id: str | None) -> Run | None:
        return next((r for r in self.runs.values() if r.user_id == user_id and r.status in ("queued", "running")), None)
