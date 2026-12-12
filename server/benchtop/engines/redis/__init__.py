"""The Redis engine (the Redis course).

Every code run gets a sandbox of its own from the redislab: real ``redis-server`` (and
``redis-sentinel``) processes in the topology the lesson asks for, with a random
password, a command tap in front of every node, and the lesson's seed data. The learner's
``main.py`` runs in the platform runner with ``REDIS_URL`` and friends pointing at the
taps. While it runs, the engine pulls the tap's records (shown live) and applies the
lesson's faults, on a timer or when the program sends a given command. Afterwards the
checks read Redis through admin connections and grade the records. Incidents get a
read-only console on the gigtix scenario's Redis.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from dataclasses import dataclass, field
from urllib.parse import quote

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ... import runner
from ...config import env
from ...plugins import Lesson
from ..base import Engine, sse
from . import checks
from .labclient import LabClient, LabUnavailable
from .store import Run, Store, topology_view

log = logging.getLogger("benchtop.redis")

#: Directives a config lesson may set (everything else is the lab's base configuration).
CONFIG_ALLOWED = {
    "maxmemory-policy", "maxmemory-samples", "appendonly", "appendfsync", "save", "min-replicas-to-write", "min-replicas-max-lag",
    "notify-keyspace-events", "lazyfree-lazy-user-del", "lazyfree-lazy-eviction", "lazyfree-lazy-expire", "busy-reply-threshold",
    "cluster-require-full-coverage", "cluster-allow-reads-when-down", "hash-max-listpack-entries", "hash-max-listpack-value",
    "maxmemory",
}


@dataclass
class RedisSettings:
    run_timeout: float = 30
    runner_url: str = ""
    lab_url: str = field(default_factory=lambda: env("BENCHTOP_REDISLAB_URL", "http://redislab:8090"))
    # How the engine reaches nodes' real ports for checks (defaults to the host the lab reports).
    admin_host: str = field(default_factory=lambda: env("BENCHTOP_REDISLAB_ADMIN_HOST", ""))
    keep_s: float = field(default_factory=lambda: float(env("BENCHTOP_REDIS_KEEP_S", "300")))  # sandboxes outlive their run this long
    scenario_url: str = field(default_factory=lambda: env("BENCHTOP_REDIS_GIGTIX_URL", "http://gigtix:8095"))
    grafana_url: str = field(default_factory=lambda: env("BENCHTOP_REDIS_GRAFANA_URL", env("GRAFANA_PUBLIC_URL", "http://localhost:3000")))


class ConsoleRequest(BaseModel):
    line: str


def parse_config(text: str) -> tuple[dict, list[str]]:
    """A learner's redis.conf fragment -> directives, plus errors in plain words."""
    conf: dict[str, str] = {}
    errors: list[str] = []
    for i, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        key = parts[0].lower()
        val = parts[1].strip() if len(parts) > 1 else ""
        if key not in CONFIG_ALLOWED:
            errors.append(f"line {i}: `{key}` can't be set in this lesson (allowed: {', '.join(sorted(CONFIG_ALLOWED))})")
            continue
        if val.startswith('"') and val.endswith('"'):
            val = val[1:-1]
        conf[key] = val
    return conf, errors


def url_for(node: dict, password: str) -> str:
    return f"redis://:{quote(password, safe='')}@{node['host']}:{node['port']}/0"


def run_env(state: dict) -> dict[str, str]:
    """The environment a program gets: URLs of the taps in front of the sandbox's nodes."""
    pw = state["password"]
    nodes = {n["name"]: n for n in state["nodes"]}
    t = state["topology"]
    out: dict[str, str] = {"REDIS_PASSWORD": pw}
    main = nodes.get("redis") or nodes.get("primary") or nodes.get("node-1") or nodes.get("site-a")
    if main:
        out |= {"REDIS_URL": url_for(main, pw), "REDIS_HOST": main["host"], "REDIS_PORT": str(main["port"])}
    reps = [n for name, n in nodes.items() if name.startswith("replica-")]
    if reps:
        out["REDIS_REPLICA_URL"] = url_for(reps[0], pw)
        out["REDIS_REPLICA_URLS"] = ",".join(url_for(r, pw) for r in reps)
    sents = [n for name, n in nodes.items() if name.startswith("sentinel-")]
    if sents:
        out["SENTINELS"] = ",".join(f"{s['host']}:{s['port']}" for s in sents)
        out["SENTINEL_MASTER"] = "lab"
    if t == "cluster":
        out["REDIS_CLUSTER_URL"] = url_for(nodes["node-1"], pw)
        out["REDIS_CLUSTER_NODES"] = ",".join(f"{n['host']}:{n['port']}" for name, n in nodes.items() if name.startswith("node-"))
    if t == "sites":
        out["SITE_A_URL"] = url_for(nodes["site-a"], pw)
        out["SITE_B_URL"] = url_for(nodes["site-b"], pw)
    return out


def _at(spec) -> float:
    if isinstance(spec, (list, tuple)) and len(spec) == 2:
        return random.uniform(float(spec[0]), float(spec[1]))
    if isinstance(spec, dict):
        return random.uniform(float(spec.get("min", 0)), float(spec.get("max", spec.get("min", 0))))
    return float(spec or 0)


class RedisEngine(Engine):
    name = "redis"
    run_kinds = ("code", "config")
    checks = checks

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        s = self.settings
        self.s = RedisSettings(run_timeout=s.run_timeout, runner_url=s.runner_url)
        self.store = Store()
        self.lab = LabClient(self.s.lab_url, self.http, self.s.admin_host)
        self.tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------ lifecycle
    async def startup(self) -> None:
        if self.settings.environment == "unit":
            return
        await self.lab.start()

    async def shutdown(self) -> None:
        for t in list(self.tasks):
            t.cancel()
        await self.lab.close()

    def _spawn(self, coro) -> asyncio.Task:
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)
        return t

    # ------------------------------------------------------------ meta
    def meta(self) -> dict:
        return super().meta() | {"grafana_url": self.s.grafana_url}

    async def health(self) -> dict:
        base, lab, run = await asyncio.gather(super().health(), self.lab.health(), self.runner_health())
        return base | {"lab": lab, "runner": run}

    def lesson_extras(self, lesson: Lesson) -> dict:
        if lesson.kind not in self.run_kinds:
            return {"env": {}}
        spec = lesson.meta.get("redis") or {}
        t = spec.get("topology", "standalone")
        h, pw = "<lab-host>", "<password>"
        fake_nodes = {
            "standalone": ["redis"], "replicated": ["primary"] + [f"replica-{i + 1}" for i in range(int(spec.get("replicas", 1)))],
            "sentinel": ["primary"] + [f"replica-{i + 1}" for i in range(int(spec.get("replicas", 2)))] + ["sentinel-1", "sentinel-2", "sentinel-3"],
            "cluster": [f"node-{i + 1}" for i in range(6)], "sites": ["site-a", "site-b"],
        }.get(t, ["redis"])
        state = {"password": pw, "topology": t, "nodes": [{"name": n, "host": h, "port": f"<{n}-port>"} for n in fake_nodes]}
        e = run_env(state)
        e["REDIS_PASSWORD"] = pw
        return {"env": e, "topology": t}

    # ------------------------------------------------------------ runs
    def active_for(self, user_id: str) -> bool:
        return self.store.active_for(user_id) is not None

    async def start_run(self, lesson: Lesson, code: str, user) -> dict:
        if lesson.kind not in self.run_kinds:
            raise HTTPException(400, "This lesson has nothing to run.")
        if self.store.active_for(user.id):
            raise HTTPException(409, "You already have a run in progress; it has to finish first.")
        run = self.store.create(lesson.id, code, user.id)
        self._spawn(self.drive(run, lesson, user.id))
        return run.summary()

    def run_snapshot(self, run: Run) -> dict:
        return run.full()

    async def save(self, run: Run) -> None:
        try:
            await self.db.save_run(run.user_id, run.summary() | {"code": run.code})
        except Exception:
            log.exception("could not save run %s", run.id)

    def say(self, run: Run, text: str, stream: str = "system") -> None:
        line = {"stream": stream, "text": text, "t": run.ms()}
        run.output.append(line)
        run.emit("output", line)

    def fail_run(self, run: Run, text: str) -> None:
        self.say(run, text)
        run.exit_code, run.status = -1, "error"
        run.ended_at = time.time()
        run.emit("status")

    async def drive(self, run: Run, lesson: Lesson, owner: str) -> None:
        rt = lesson.meta.get("runtime") or {}
        spec = dict(lesson.meta.get("redis") or {})
        timeout = min(float(rt.get("timeout", self.s.run_timeout)), max(self.s.run_timeout * 3, 90))
        support = {name: f["content"] for name, f in lesson.files.items() if name not in ("starter", "solution") and f.get("content") is not None and f.get("ship", True)}
        program = run.code
        if lesson.kind == "config":
            conf, errors = parse_config(run.code)
            if errors:
                for e in errors:
                    self.say(run, e, "stderr")
                self.fail_run(run, "The configuration was not applied.")
                await self.save(run)
                return
            spec["config"] = {**(spec.get("config") or {}), **conf}
            entry = (lesson.meta.get("config") or {}).get("program", "workload.py")
            program = support.pop(entry, "")
            if not program:
                self.fail_run(run, f"This lesson has no {entry} to run (a lesson bug).")
                return
            self.say(run, "applied: " + (", ".join(f"{k} {v}" for k, v in conf.items()) or "(no directives)"))
        events = list(spec.pop("events", []) or [])
        run.status = "preparing"
        run.emit("status")
        t0 = time.monotonic()
        try:
            state = await self.lab.create(owner, lesson.id, spec)
        except LabUnavailable as e:
            self.fail_run(run, f"Could not start Redis for this run: {e}")
            await self.save(run)
            return
        run.sandbox = state
        names = ", ".join(n["name"] for n in state["nodes"])
        self.say(run, f"{state['topology']} ready in {time.monotonic() - t0:.1f} s: {names}")
        run.emit("topology", topology_view(state, None))
        env_ = run_env(state) | {"BENCHTOP_RUN_ID": run.id, "MALLOC_ARENA_MAX": "2"} | {k: str(v) for k, v in (rt.get("env") or {}).items()}
        # Faults with no trigger apply before the program starts (for example a reply-hold rule).
        for ev in [e for e in events if "at" not in e and "after" not in e]:
            await self.apply(run, ev)
        timed = [e for e in events if "at" in e or "after" in e]
        mem = int(rt.get("memory_mb", 512))
        stream = (
            runner.execute_remote(self.s.runner_url, program, env_, timeout=timeout, auto_instrument=False, files=support)
            if self.s.runner_url
            else runner.execute_local(program, env_, timeout=timeout, auto_instrument=False, memory_mb=mem, files=support)
        )
        run.status = "running"
        run.started_at = time.time()
        run.emit("status")
        done = asyncio.Event()
        poller = self._spawn(self.follow(run, timed, done))
        try:
            async for ev in stream:
                if ev["type"] == "output":
                    line = {"stream": ev["stream"], "text": ev["text"], "t": ev.get("t")}
                    if len(run.output) < 4000:
                        run.output.append(line)
                        run.emit("output", line)
                elif ev["type"] == "start":
                    self.say(run, f"$ {ev['command'].replace('main.py', (lesson.meta.get('config') or {}).get('program', 'workload.py') if lesson.kind == 'config' else 'main.py')}")
                elif ev["type"] == "exit":
                    run.exit_code = ev["code"]
                    run.duration_ms = ev["duration_ms"]
        except Exception as e:
            log.exception("run %s failed", run.id)
            self.say(run, f"Runner error: {e}")
            run.exit_code = -1
        run.ended_at = time.time()
        run.status = "collecting"
        run.emit("status")
        await asyncio.sleep(float(spec.get("settle_s", 0.3)))
        done.set()
        try:
            await asyncio.wait_for(poller, 5)
        except Exception:
            pass
        await self.collect(run, lesson)

    async def apply(self, run: Run, ev: dict) -> None:
        args = {k: v for k, v in ev.items() if k not in ("op", "at", "after", "note")}
        try:
            state = await self.lab.op(run.sandbox["id"], ev["op"], args)
            run.sandbox = state
            label = ev.get("note") or f"{ev['op']} " + " ".join(f"{k}={v}" for k, v in args.items())
            t = round(time.time() - (run.started_at or time.time()), 2)
            run.faults.append({"t": t, "op": ev["op"], "label": label})
            self.say(run, f"lab: {label}" + (f" ({t:.2f} s into the run)" if run.started_at else ""))
            run.emit("topology", topology_view(state, run.sync))
        except LabUnavailable as e:
            self.say(run, f"lab: could not apply {ev['op']}: {e}")

    async def follow(self, run: Run, timed: list[dict], done: asyncio.Event) -> None:
        """Pull records while the program runs; fire faults on time or on the program's commands."""
        sid = run.sandbox["id"]
        since = 0
        pending = list(timed)
        due: dict[int, float] = {}
        while True:
            try:
                r = await self.lab.records(sid, since)
                run.add_records(r["records"])
                since = r["next"]
                run.conns, run.events, run.sync = r.get("conns", []), r.get("events", []), r.get("sync")
            except Exception as e:
                log.debug("records %s: %s", sid, e)
            now = time.time()
            base = run.first_command_at or (run.started_at or now) + 1.5
            for i, ev in enumerate(list(pending)):
                fire = False
                if "after" in ev:
                    a = ev["after"]
                    n = len(checks._filter({"records": run.records}, {"cmd": a.get("cmd"), "args": a.get("args"), "client": a.get("client")}))
                    fire = n >= int(a.get("nth", 1))
                else:
                    key = id(ev)
                    if key not in due and (run.first_command_at or now - (run.started_at or now) > 1.5):
                        due[key] = base + _at(ev["at"])
                    fire = key in due and now >= due[key]
                if fire:
                    pending.remove(ev)
                    await self.apply(run, ev)
            if done.is_set():
                return
            await asyncio.sleep(0.1)

    async def collect(self, run: Run, lesson: Lesson) -> None:
        lesson_checks = [c for c in lesson.checks() if c["type"] not in checks.DEFERRED]
        try:
            run.sandbox = await self.lab.state(run.sandbox["id"])
            sync = run.sandbox.get("sync")
            if sync and not sync.get("cut"):
                # Active-active: let the last writes cross the WAN before the checks read either site.
                await asyncio.sleep(float(sync.get("delay_ms", 0)) / 1000 + 0.5)
                run.sandbox = await self.lab.state(run.sandbox["id"])
        except Exception as e:
            log.warning("state %s: %s", run.id, e)
        admin = checks.Admin(self.lab, run.sandbox)
        ctx = {"admin": admin, "records": run.records, "conns": run.conns, "events": run.events, "output": run.output, "exit_code": run.exit_code,
               "duration_ms": run.duration_ms, "collecting": True}
        run.checks = await checks.evaluate(lesson_checks, run, ctx)
        run.emit("status")
        ctx["collecting"] = False
        try:
            run.checks = await checks.evaluate(lesson_checks, run, ctx)
        except Exception as e:
            log.exception("collect failed for %s", run.id)
            self.say(run, f"Could not read Redis after the run: {e}")
        try:
            run.redis_view = await self.snapshot(admin)
        except Exception as e:
            log.warning("snapshot failed for %s: %s", run.id, e)
        await admin.close()
        run.status = "done" if run.exit_code == 0 else "error"
        run.emit("status")
        await self.save(run)
        self._spawn(self.expire(run.sandbox.get("id")))

    async def expire(self, sid: str | None) -> None:
        if not sid:
            return
        await asyncio.sleep(self.s.keep_s)
        await self.lab.destroy(sid)

    async def snapshot(self, admin: checks.Admin) -> dict:
        """What the sandbox's Redis holds after the run, for the Keys and Topology tabs."""
        out = {}
        for n in admin.nodes():
            cl = admin.client(n["name"])
            try:
                info = await cl.info()
            except Exception as e:
                out[n["name"]] = {"error": f"{type(e).__name__}"}
                continue
            keys = []
            cursor, seen = 0, 0
            while True:
                cursor, batch = await cl.scan(cursor, count=200)
                for k in batch:
                    if k.startswith("_lab:"):
                        continue
                    seen += 1
                    if len(keys) < 60:
                        keys.append(k)
                if cursor == 0 or seen > 5000:
                    break
            rows = []
            for k in sorted(keys):
                try:
                    p = cl.pipeline(transaction=False)
                    p.type(k)
                    p.ttl(k)
                    p.memory_usage(k)
                    t, ttl, mem = await p.execute()
                    rows.append({"key": k, "type": t, "ttl": ttl, "bytes": mem})
                except Exception:
                    rows.append({"key": k})
            out[n["name"]] = {
                "role": info.get("role"), "keys": info.get("db0", {}).get("keys", 0) if isinstance(info.get("db0"), dict) else 0,
                "used_memory_human": info.get("used_memory_human"), "maxmemory_policy": info.get("maxmemory_policy"),
                "evicted_keys": info.get("evicted_keys"), "expired_keys": info.get("expired_keys"), "connected_clients": info.get("connected_clients"),
                "aof_enabled": info.get("aof_enabled"), "rows": rows, "truncated": max(0, seen - len(rows)),
            }
        return out

    async def run_events(self, run: Run, request: Request) -> StreamingResponse:
        async def stream():
            q = run.subscribe()
            try:
                yield sse("snapshot", run.full())
                last_c, dirty_c, dirty_status = 0.0, False, False
                while True:
                    try:
                        kind, data = await asyncio.wait_for(q.get(), timeout=0.25)
                        if kind == "output":
                            yield sse("output", data)
                        elif kind == "commands":
                            dirty_c = True
                        elif kind == "status":
                            dirty_status = True
                        elif kind == "topology":
                            yield sse("topology", data)
                    except asyncio.TimeoutError:
                        pass
                    now = time.monotonic()
                    if dirty_c and now - last_c > 0.4:
                        yield sse("commands", run.commands_view())
                        dirty_c, last_c = False, now
                    if dirty_status:
                        yield sse("status", run.summary())
                        dirty_status = False
                    if await request.is_disconnected():
                        break
                    if run.status in ("done", "error") and q.empty():
                        yield sse("commands", run.commands_view())
                        yield sse("redis", run.redis_view)
                        yield sse("topology", topology_view(run.sandbox, run.sync))
                        yield sse("status", run.summary())
                        yield "event: end\ndata: {}\n\n"
                        break
            finally:
                run.unsubscribe(q)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ------------------------------------------------------------ routes
    def install(self) -> None:
        app, store, s = self.app, self.store, self.s
        cid = self.course.id
        catalog = app.state.catalog

        def console_lesson(pack: str, slug: str) -> Lesson:
            found = catalog.lesson(f"{pack}/{slug}")
            if not found or found[0].id != cid:
                raise HTTPException(404, f"No Redis lesson {pack}/{slug}")
            lesson = found[1]
            if not lesson.meta.get("console"):
                raise HTTPException(400, "This lesson has no console.")
            return lesson

        @app.post("/api/lessons/{pack}/{slug}/console")
        async def console(pack: str, slug: str, req: ConsoleRequest) -> dict:
            console_lesson(pack, slug)
            try:
                r = await self.http.post(s.scenario_url.rstrip("/") + "/console", json={"line": req.line[:500]}, timeout=10)
                return r.json()
            except Exception as e:
                return {"ok": False, "output": f"(error) gigtix is unreachable ({type(e).__name__}); is the scenario running?"}

        @app.get(f"/api/courses/{cid}/runs/{{run_id}}/commands")
        async def run_commands(run_id: str, request: Request) -> dict:
            run = store.get(run_id)
            if not run or (run.user_id != request.state.user.id and request.state.user.role != "admin"):
                raise HTTPException(404, "Unknown run")
            return run.commands_view(limit=5000)


__all__ = ["RedisEngine", "parse_config", "run_env"]
