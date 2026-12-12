"""In-memory runs for the Redis engine.

A run owns one lab sandbox (its own redis-server processes) and the tap's records of what
its program sent. Records, connections and lab events are pulled from the lab while the
program runs, so the UI can show commands as they happen.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from typing import Any

MAX_RUNS = 80
MAX_RECORDS = 20000


@dataclass
class Run:
    id: str
    lesson: str
    code: str
    user_id: str | None = None
    created: float = field(default_factory=time.time)
    status: str = "queued"  # queued | preparing | running | collecting | done | error
    exit_code: int | None = None
    duration_ms: float | None = None
    output: list[dict] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    sandbox: dict = field(default_factory=dict)  # the lab's state of this run's sandbox
    records: list[dict] = field(default_factory=list)
    conns: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    sync: dict | None = None
    faults: list[dict] = field(default_factory=list)  # faults the engine applied, with when
    started_at: float | None = None  # wall clock of the program's start
    first_command_at: float | None = None
    ended_at: float | None = None
    redis_view: dict = field(default_factory=dict)  # what Redis holds after the run (for the UI)
    started_mono: float = field(default_factory=time.monotonic)
    _listeners: list[asyncio.Queue] = field(default_factory=list)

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

    def add_records(self, recs: list[dict]) -> None:
        room = MAX_RECORDS - len(self.records)
        if room > 0 and recs:
            self.records.extend(recs[:room])
            if self.first_command_at is None:
                self.first_command_at = self.records[0]["t0"]
            self.emit("commands")

    def program_records(self) -> list[dict]:
        """Commands the program sent: the handshake redis-py does on connect is kept but marked."""
        return self.records

    def commands_view(self, limit: int = 400) -> dict:
        recs = self.program_records()
        t0 = self.started_at or (recs[0]["t0"] if recs else time.time())
        names = {c["conn"]: c.get("name") or "" for c in self.conns}
        rows = [{
            "t": round((r["t0"] - t0) * 1000), "ms": round(((r.get("t1") or r["t0"]) - r["t0"]) * 1000, 2), "node": r["node"], "conn": r["conn"],
            "client": r.get("client") or names.get(r["conn"], ""), "cmd": r["cmd"], "args": r.get("args") or [], "nargs": r.get("nargs", 0), "batch": r.get("batch"),
            "err": r.get("err"), "held": r.get("held_ms"), "handshake": r.get("handshake", False), "reply": r.get("reply"),
        } for r in recs[-limit:]]
        return summarize(recs, self.conns) | {"rows": rows, "truncated": max(0, len(recs) - limit), "faults": self.faults, "events": self.events[-60:]}

    def summary(self) -> dict:
        return {
            "id": self.id, "lesson": self.lesson, "created": self.created, "status": self.status, "exit_code": self.exit_code,
            "duration_ms": self.duration_ms, "topology": self.sandbox.get("topology"), "counts": summarize(self.program_records(), self.conns), "checks": self.checks,
        }

    def full(self) -> dict:
        return self.summary() | {"output": self.output, "commands": self.commands_view(), "redis": self.redis_view, "topology_view": topology_view(self.sandbox, self.sync)}


def summarize(recs: list[dict], conns: list[dict]) -> dict:
    work = [r for r in recs if not r.get("handshake")]
    cmds = Counter(r["cmd"] for r in work)
    errs = Counter((r.get("err") or "").split(" ")[0] for r in work if r.get("err"))
    trips = len({(r["conn"], r.get("batch")) for r in work})
    return {
        "commands": len(work), "round_trips": trips, "connections": len(conns), "errors": sum(errs.values()),
        "by_command": dict(cmds.most_common(12)), "by_error": dict(errs.most_common(6)),
        "nodes": dict(Counter(r["node"] for r in work)),
    }


def topology_view(state: dict, sync: dict | None) -> dict:
    if not state:
        return {}
    return {
        "topology": state.get("topology"),
        "nodes": [{"name": n["name"], "kind": n["kind"], "role": n["role"], "state": n["state"], "port": n["port"], "faults": n.get("faults", {})} for n in state.get("nodes", [])],
        "sync": sync,
    }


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
        return next((r for r in self.runs.values() if r.user_id == user_id and r.status in ("queued", "preparing", "running")), None)
