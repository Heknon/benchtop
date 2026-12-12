"""Helper for the evidence scripts: a redislab running in a background thread.

Run from the Benchtop root: ``python3 courses/redis/docs/evidence/<script>.py``.
Uses the Redis 8.2.13 binaries the course pins (``BENCHTOP_REDIS_BIN_DIR``,
default ``/opt/redis-8.2.13/bin``, copied out of the ``redis:8.2.13`` image).
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "server"))
os.environ.setdefault("BENCHTOP_REDIS_BIN_DIR", "/opt/redis-8.2.13/bin")
os.environ.setdefault("BENCHTOP_REDIS_MODULES_DIR", "/opt/redis-8.2.13/modules")

from benchtop.engines.redis.lab import Lab  # noqa: E402


class LabThread:
    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.lab = self.call(self._make())

    async def _make(self) -> Lab:
        return Lab()

    def call(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(120)

    def sandbox(self, spec: dict, lesson: str = "evidence"):
        sb = self.call(self.lab.create("evidence", lesson, spec))
        st = self.call(sb.state())
        return sb, st

    def op(self, sb, op: str, **args):
        return self.call(sb.op(op, args))

    def destroy(self, sb) -> None:
        self.call(self.lab.destroy(sb.id))


def port(st: dict, name: str) -> int:
    return next(n["port"] for n in st["nodes"] if n["name"] == name)


def show(label: str, value) -> None:
    print(f"{label}: {value}")
