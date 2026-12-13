"""How the engine reaches the redislab: over HTTP (``BENCHTOP_REDISLAB_URL``) or, for a
one-process development setup (``BENCHTOP_REDISLAB_URL=embedded``), a Lab in this process.

Either way the engine sees the same calls: create a sandbox, apply an operation, read its
state and records, destroy it. Checks read Redis itself through admin connections to each
node's real port (not through the tap, so checking never shows up in a run's records).
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import httpx
import redis.asyncio as aioredis


class LabUnavailable(Exception):
    pass


class LabClient:
    def __init__(self, url: str, http: httpx.AsyncClient, admin_host: str = ""):
        self.url = url.rstrip("/")
        self.http = http
        self.admin_host = admin_host
        self._lab = None
        self._reaper: asyncio.Task | None = None

    @property
    def embedded(self) -> bool:
        return self.url == "embedded"

    async def start(self) -> None:
        if self.embedded and self._lab is None:
            import shutil

            from .lab import Lab

            self._lab = Lab()
            shutil.rmtree(self._lab.s.data_dir, ignore_errors=True)
            self._lab.s.data_dir.mkdir(parents=True, exist_ok=True)
            self._reaper = asyncio.create_task(self._lab.reap())

    async def close(self) -> None:
        if self._reaper:
            self._reaper.cancel()
        if self._lab:
            await self._lab.close()

    async def _call(self, method: str, path: str, json: Any = None, timeout: float = 60) -> dict:
        try:
            r = await self.http.request(method, self.url + path, json=json, timeout=timeout)
        except httpx.HTTPError as e:
            raise LabUnavailable(f"the Redis lab is unreachable ({type(e).__name__})") from e
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail")
            except ValueError:
                detail = r.text[:300]
            raise LabUnavailable(str(detail))
        return r.json()

    async def health(self) -> dict:
        if self.embedded:
            from .lab import _bin_dir

            ok = (_bin_dir() / "redis-server").exists()
            return {"ok": ok, "detail": f"embedded lab, {len(self._lab.sandboxes) if self._lab else 0} sandboxes" if ok else f"no redis-server in {_bin_dir()}"}
        try:
            j = await self._call("GET", "/healthz", timeout=3)
            return {"ok": bool(j.get("ok")), "detail": f"{j.get('sandboxes', 0)}/{j.get('max', '?')} sandboxes"}
        except LabUnavailable as e:
            return {"ok": False, "detail": str(e)}

    async def create(self, owner: str, lesson: str, spec: dict) -> dict:
        if self.embedded:
            from .lab import LabError

            try:
                sb = await self._lab.create(owner, lesson, spec)
            except LabError as e:
                raise LabUnavailable(str(e)) from e
            return await sb.state()
        return await self._call("POST", "/sandboxes", {"owner": owner, "lesson": lesson, "spec": spec}, timeout=90)

    async def op(self, sid: str, op: str, args: dict) -> dict:
        if self.embedded:
            from .lab import LabError

            try:
                sb = self._lab.get(sid)
                await sb.op(op, args)
                return await sb.state()
            except LabError as e:
                raise LabUnavailable(str(e)) from e
        return await self._call("POST", f"/sandboxes/{sid}/op", {"op": op, "args": args})

    async def state(self, sid: str) -> dict:
        if self.embedded:
            return await self._lab.get(sid).state()
        return await self._call("GET", f"/sandboxes/{sid}")

    async def records(self, sid: str, since: int = 0) -> dict:
        if self.embedded:
            sb = self._lab.get(sid)
            return {"records": sb.records[since:since + 5000], "next": min(len(sb.records), since + 5000), "conns": sb.conns[-2000:], "events": sb.events[-100:],
                    "sync": sb.agent.public() if sb.agent else None}
        return await self._call("GET", f"/sandboxes/{sid}/records?since={since}", timeout=10)

    async def destroy(self, sid: str) -> None:
        with contextlib.suppress(Exception):
            if self.embedded:
                await self._lab.destroy(sid)
            else:
                await self._call("DELETE", f"/sandboxes/{sid}", timeout=20)

    def admin(self, state: dict, node: str, timeout: float = 5) -> aioredis.Redis:
        """An admin connection to a node's real port (bypasses the tap)."""
        port = next((n["port"] for n in state["admin"] if n["name"] == node), None)
        if port is None:
            raise LabUnavailable(f"no node {node!r} in this sandbox")
        host = "127.0.0.1" if self.embedded else (self.admin_host or state["host"])
        return aioredis.Redis(host=host, port=port, password=state["password"], decode_responses=True, socket_timeout=timeout, socket_connect_timeout=timeout)
