"""In-memory store for runs and the broker state they produced.

Every run gets its own vhost (``run-<id>``), so attribution is free: whatever
exists in that vhost, whatever happened in it, belongs to that run.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

MAX_RUNS = 60
MAX_EVENTS = 3000
MAX_LEDGER = 20000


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
    backends: dict[str, dict] = field(default_factory=dict)
    vhost: str = ""
    user: str = ""
    lab_user: str = "guest"
    password: str = ""
    snapshot: dict = field(default_factory=dict)  # Broker.snapshot after the run
    live: dict = field(default_factory=dict)  # latest snapshot while running
    peaks: dict = field(default_factory=lambda: {"connections": 0, "channels": 0, "consumers": 0, "queues": {}})
    messages: dict[str, list[dict]] = field(default_factory=dict)  # drained, per queue
    events: list[dict] = field(default_factory=list)
    ledger: list[dict] = field(default_factory=list)
    ledger_rules: dict = field(default_factory=dict)
    kv: dict[str, Any] = field(default_factory=dict)
    nodes: list[dict] = field(default_factory=list)
    probe: dict | None = None
    tracer: Any = None
    trace: list[dict] = field(default_factory=list)  # firehose records: every publish and delivery
    started_mono: float = field(default_factory=time.monotonic)
    version: int = 0
    _listeners: list[asyncio.Queue] = field(default_factory=list)

    # -- event fan-out -------------------------------------------------
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._listeners.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._listeners:
            self._listeners.remove(q)

    def emit(self, kind: str, data: Any = None) -> None:
        self.version += 1
        for q in list(self._listeners):
            q.put_nowait((kind, data))

    def ms(self) -> float:
        return round((time.monotonic() - self.started_mono) * 1000, 1)

    # -- broker state --------------------------------------------------
    def add_event(self, ev: dict) -> None:
        props = ev.get("props") or {}
        # The lab's own connections (tracer, publishing fixtures) aren't the learner's.
        if props.get("user") == self.lab_user or str(props.get("queue", props.get("name", ""))).startswith("lab.") or str(props.get("destination_name", "")).startswith("lab."):
            return
        if len(self.events) < MAX_EVENTS:
            self.events.append(ev | {"t": self.ms()})
            self.emit("broker")

    def observe(self, snap: dict) -> None:
        """A live snapshot while the program runs: remember the peaks."""
        self.live = snap
        p = self.peaks
        p["connections"] = max(p["connections"], len(snap.get("connections", [])))
        p["channels"] = max(p["channels"], len(snap.get("channels", [])))
        p["consumers"] = max(p["consumers"], len(snap.get("consumers", [])))
        for q in snap.get("queues", []):
            qp = p["queues"].setdefault(q["name"], {"messages": 0, "ready": 0, "unacked": 0, "consumers": 0})
            for k in qp:
                qp[k] = max(qp[k], int(q.get(k) or 0))
        self.emit("broker")

    def broker(self) -> dict:
        """What checks read."""
        return {
            "vhost": self.vhost,
            "snapshot": self.snapshot or self.live,
            "messages": self.messages,
            "events": self.events,
            "peaks": self.peaks,
            "ledger": self.ledger,
            "nodes": self.nodes,
            "probe": self.probe,
            "trace": self.trace,
            "lab_user": self.lab_user,
            "user": self.user,
        }

    def summary(self) -> dict:
        snap = self.snapshot or self.live
        return {
            "id": self.id,
            "lesson": self.lesson,
            "created": self.created,
            "status": self.status,
            "exit_code": self.exit_code,
            "duration_ms": self.duration_ms,
            "vhost": self.vhost,
            "counts": {
                "queues": len(snap.get("queues", [])),
                "exchanges": len(snap.get("exchanges", [])),
                "bindings": len(snap.get("bindings", [])),
                "messages": sum(int(q.get("messages") or 0) for q in snap.get("queues", [])),
                "events": len(self.events),
                "ledger": len(self.ledger),
            },
            "checks": self.checks,
            "backends": self.backends,
        }

    def full(self) -> dict:
        return self.summary() | {"output": self.output, "broker": self.broker() | {"live": self.live}}


class Store:
    def __init__(self) -> None:
        self.runs: "OrderedDict[str, Run]" = OrderedDict()
        self.by_vhost: dict[str, str] = {}

    def active_for(self, user_id: str | None) -> Run | None:
        """A run whose program is still executing."""
        return next((r for r in self.runs.values() if r.user_id == user_id and r.status in ("queued", "running")), None)

    def create(self, lesson: str, code: str, user_id: str | None = None) -> Run:
        run = Run(id=uuid.uuid4().hex[:10], lesson=lesson, code=code, user_id=user_id)
        run.vhost = f"run-{run.id}"
        run.user = f"run-{run.id}"
        self.runs[run.id] = run
        self.by_vhost[run.vhost] = run.id
        while len(self.runs) > MAX_RUNS:
            _, old = self.runs.popitem(last=False)
            self.by_vhost.pop(old.vhost, None)
        return run

    def get(self, run_id: str) -> Run | None:
        return self.runs.get(run_id)

    def for_vhost(self, vhost: str) -> Run | None:
        rid = self.by_vhost.get(vhost)
        return self.runs.get(rid) if rid else None
