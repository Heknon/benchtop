"""Execute shell commands in a workspace: ``bash -lc '<command>'`` in ``/workspaces/<ws>``.

The runner works in-process for development, or as its own service (compose) so learner
commands run in a separate container with their own user, limits and network. Both stream
output as events: ``start``, ``output`` (stdout/stderr/system), ``exit``.

Workspace files live on a volume shared by the lab and the runner; the runner only executes.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import AsyncIterator

import httpx
from pydantic import BaseModel

MAX_OUTPUT_LINES = 4000
MAX_LINE_CHARS = 4000
WS_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,30}$")

log = logging.getLogger(__name__)


def _limits(cpu_s: int):
    def apply() -> None:  # pragma: no cover - runs in the child
        try:
            import resource

            resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
            nproc = int(os.getenv("BENCHTOP_TERRAFORM_RUNNER_NPROC", "0"))
            if nproc:
                resource.setrlimit(resource.RLIMIT_NPROC, (nproc, nproc))
        except Exception:
            pass
        os.setsid()

    return apply


def resolve_cwd(root: Path, ws: str, cwd: str = "") -> Path:
    if not WS_RE.match(ws):
        raise ValueError(f"bad workspace id {ws!r}")
    base = (root / ws).resolve()
    target = (base / cwd).resolve() if cwd else base
    if target != base and base not in target.parents:
        raise ValueError("cwd escapes the workspace")
    return target


async def execute_local(
    command: str,
    cwd: Path,
    env: dict[str, str],
    *,
    timeout: float = 120,
    tool_path: str = "",
) -> AsyncIterator[dict]:
    """Run one bash command and stream its output line by line."""
    cwd.mkdir(parents=True, exist_ok=True)
    path = ":".join(p for p in [tool_path, os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")] if p)
    child_env = {"PATH": path, "LANG": "C.UTF-8", "TERM": "dumb", "HOME": str(cwd)} | env
    # Terraform colours are useful in the terminal; graders ask for -no-color themselves.
    started = time.monotonic()
    queue: asyncio.Queue = asyncio.Queue()
    lines = 0

    async def pump(stream: asyncio.StreamReader, name: str) -> None:
        while True:
            try:
                raw = await stream.readline()
            except ValueError:  # a line longer than the buffer
                raw = await stream.read(65536)
            if not raw:
                break
            await queue.put({"type": "output", "stream": name, "text": raw.decode(errors="replace").rstrip("\n")[:MAX_LINE_CHARS], "t": round((time.monotonic() - started) * 1000)})

    def drain() -> list[dict]:
        nonlocal lines
        out = []
        while not queue.empty():
            item = queue.get_nowait()
            lines += 1
            if lines <= MAX_OUTPUT_LINES:
                out.append(item)
            elif lines == MAX_OUTPUT_LINES + 1:
                out.append({"type": "output", "stream": "system", "text": f"... output truncated after {MAX_OUTPUT_LINES} lines"})
        return out

    proc = None
    code = -1
    pumps: list[asyncio.Task] = []
    try:
        yield {"type": "start", "command": command}
        proc = await asyncio.create_subprocess_exec(
            "bash", "-lc", command, cwd=cwd, env=child_env, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=1 << 20,
            preexec_fn=_limits(int(timeout) + 30),
        )
        pumps = [asyncio.create_task(pump(proc.stdout, "stdout")), asyncio.create_task(pump(proc.stderr, "stderr"))]  # type: ignore[arg-type]
        deadline = started + timeout
        timed_out = False
        while True:
            try:
                code = await asyncio.wait_for(proc.wait(), timeout=0.1)
                break
            except asyncio.TimeoutError:
                for item in drain():
                    yield item
                if time.monotonic() > deadline:
                    timed_out = True
                    _kill(proc)
                    code = -9
                    break
        await asyncio.gather(*pumps, return_exceptions=True)
        for item in drain():
            yield item
        if timed_out:
            yield {"type": "output", "stream": "system", "text": f"Stopped: the command ran longer than {timeout:g}s."}
    finally:
        if proc is not None and proc.returncode is None:
            _kill(proc)
        for t in pumps:
            t.cancel()
    yield {"type": "exit", "code": code, "duration_ms": round((time.monotonic() - started) * 1000, 1)}


def _kill(proc) -> None:
    try:
        os.killpg(proc.pid, 9)
    except (ProcessLookupError, PermissionError):
        pass


async def execute_remote(url: str, ws: str, command: str, env: dict[str, str], *, cwd: str = "", timeout: float = 120) -> AsyncIterator[dict]:
    payload = {"ws": ws, "cwd": cwd, "command": command, "env": env, "timeout": timeout}
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout + 30, connect=5)) as client:
        try:
            async with client.stream("POST", url.rstrip("/") + "/exec", json=payload) as r:
                if r.status_code != 200:
                    yield {"type": "output", "stream": "system", "text": f"Runner returned HTTP {r.status_code}"}
                    yield {"type": "exit", "code": -1, "duration_ms": 0}
                    return
                async for line in r.aiter_lines():
                    if line.strip():
                        yield json.loads(line)
        except httpx.HTTPError as e:
            yield {"type": "output", "stream": "system", "text": f"Could not reach the runner at {url}: {type(e).__name__}"}
            yield {"type": "exit", "code": -1, "duration_ms": 0}


class ExecRequest(BaseModel):
    """POST /exec on the runner. Module level: FastAPI must resolve it by name."""
    ws: str
    command: str
    cwd: str = ""
    env: dict[str, str] = {}
    timeout: float = 120


class Runner:
    """What the lab calls: local or remote, same events."""

    def __init__(self, settings):
        self.settings = settings

    @property
    def mode(self) -> str:
        return "remote" if self.settings.runner_url else "local"

    async def stream(self, ws: str, command: str, env: dict[str, str], *, cwd: str = "", timeout: float | None = None) -> AsyncIterator[dict]:
        timeout = min(timeout or self.settings.run_timeout, 600)
        if self.settings.runner_url:
            async for ev in execute_remote(self.settings.runner_url, ws, command, env, cwd=cwd, timeout=timeout):
                yield ev
        else:
            path = resolve_cwd(self.settings.workspaces_dir, ws, cwd)
            async for ev in execute_local(command, path, env, timeout=timeout, tool_path=self.settings.tool_path):
                yield ev

    async def run(self, ws: str, command: str, env: dict[str, str], *, cwd: str = "", timeout: float | None = None) -> tuple[int, str, str]:
        """Run to completion; return (exit code, stdout, stderr)."""
        out, err, code = [], [], -1
        async for ev in self.stream(ws, command, env, cwd=cwd, timeout=timeout):
            if ev["type"] == "output":
                (out if ev["stream"] == "stdout" else err).append(ev["text"])
            elif ev["type"] == "exit":
                code = ev["code"]
        return code, "\n".join(out), "\n".join(err)

    async def healthy(self) -> tuple[bool, str]:
        if not self.settings.runner_url:
            return True, "in-process"
        try:
            async with httpx.AsyncClient(timeout=3) as c:
                r = await c.get(self.settings.runner_url.rstrip("/") + "/healthz")
                return r.status_code == 200, f"HTTP {r.status_code}"
        except httpx.HTTPError as e:
            return False, type(e).__name__


def create_runner_app():
    """Stand-alone runner service: ``python -m benchtop terraform-runner``."""
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import StreamingResponse


    app = FastAPI(title="Benchtop Terraform runner")
    root = Path(os.getenv("BENCHTOP_TERRAFORM_WORKSPACES", "/workspaces"))
    max_timeout = float(os.getenv("BENCHTOP_TERRAFORM_RUN_TIMEOUT_MAX", "600"))
    semaphore = asyncio.Semaphore(int(os.getenv("BENCHTOP_TERRAFORM_RUNNER_CONCURRENCY", "6")))

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"ok": True}

    @app.post("/exec")
    async def exec_(req: ExecRequest):
        try:
            cwd = resolve_cwd(root, req.ws, req.cwd)
        except ValueError as e:
            raise HTTPException(400, str(e))

        async def stream():
            async with semaphore:
                async for ev in execute_local(req.command, cwd, req.env, timeout=min(req.timeout, max_timeout)):
                    yield json.dumps(ev) + "\n"

        return StreamingResponse(stream(), media_type="application/x-ndjson")

    return app
