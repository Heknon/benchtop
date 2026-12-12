"""The Kafka engine (the Apache Kafka course).

Each run gets a SCRAM user ``run-<id>`` and prefixed ACLs on topics, consumer
groups and transactional ids named ``run-<id>.*`` on the shared lab cluster, so
any number of people can run lessons at once and none can touch another's data.
Programs run in the runner (Python, a single-file Java program, or a shell script
with the Kafka CLI); connector configs are posted to the lab's Connect worker with
the run's credentials as client overrides. Checks read the cluster as the admin.

The engine also exports the scenario's topics and groups as Prometheus metrics
(high watermarks, last stable offsets, committed offsets, lag, members) for
VictoriaMetrics, and gives incidents a read-only console of Kafka CLI commands.
"""

from __future__ import annotations

import asyncio
import os
import json
import logging
import time
from dataclasses import dataclass, field

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel

from ... import runner
from ...config import env
from ...plugins import Lesson
from ..base import Engine, sse
from . import checks
from . import console as kconsole
from . import holder
from .admin import KafkaAdmin, blocking
from .runs import Lifecycle, encode, render
from .store import MAX_SINK, MAX_STATS, Run, Store

log = logging.getLogger("benchtop.kafka")


@dataclass
class KafkaSettings:
    port: int = 8000
    runner_url: str = ""
    run_timeout: float = 30
    environment: str = "lab"
    # The cluster as the engine reaches it, and the admin principal.
    bootstrap: str = field(default_factory=lambda: env("BENCHTOP_KAFKA_BOOTSTRAP", "kafka1:9092,kafka2:9092,kafka3:9092"))
    admin_user: str = field(default_factory=lambda: env("BENCHTOP_KAFKA_ADMIN_USER", "admin"))
    admin_password: str = field(default_factory=lambda: env("BENCHTOP_KAFKA_ADMIN_PASSWORD", "admin-secret"))
    # The cluster, the registry and the API as learner programs reach them (from the runner).
    runner_bootstrap: str = field(default_factory=lambda: env("BENCHTOP_KAFKA_RUNNER_BOOTSTRAP", env("BENCHTOP_KAFKA_BOOTSTRAP", "kafka1:9092,kafka2:9092,kafka3:9092")))
    runner_ssl_bootstrap: str = field(default_factory=lambda: env("BENCHTOP_KAFKA_RUNNER_SSL_BOOTSTRAP", "kafka1:9094,kafka2:9094,kafka3:9094"))
    runner_registry_url: str = field(default_factory=lambda: env("BENCHTOP_KAFKA_RUNNER_REGISTRY_URL", env("BENCHTOP_KAFKA_REGISTRY_URL", "http://registry:8080/apis/ccompat/v7")))
    runner_api: str = field(default_factory=lambda: env("BENCHTOP_KAFKA_RUNNER_API", "http://benchtop:8000"))
    registry_url: str = field(default_factory=lambda: env("BENCHTOP_KAFKA_REGISTRY_URL", "http://registry:8080/apis/ccompat/v7"))
    connect_url: str = field(default_factory=lambda: env("BENCHTOP_KAFKA_CONNECT_URL", "http://connect:8083"))
    # A directory the engine shares with the Connect worker (file connectors), one folder per run.
    connect_files: str = field(default_factory=lambda: env("BENCHTOP_KAFKA_CONNECT_FILES", "/var/lib/benchtop/kafka-connect"))
    # The same directory as the Connect worker sees it.
    connect_files_remote: str = field(default_factory=lambda: env("BENCHTOP_KAFKA_CONNECT_FILES_REMOTE", env("BENCHTOP_KAFKA_CONNECT_FILES", "/var/lib/benchtop/kafka-connect")))
    ca_file: str = field(default_factory=lambda: env("BENCHTOP_KAFKA_CA_FILE", "/app/courses/kafka/deploy/kafka/tls/ca.pem"))
    kafka_home: str = field(default_factory=lambda: env("KAFKA_HOME", "/opt/kafka"))
    keep_s: float = field(default_factory=lambda: float(env("BENCHTOP_KAFKA_KEEP_S", "600")))
    grafana_url: str = field(default_factory=lambda: env("BENCHTOP_KAFKA_GRAFANA_URL", env("GRAFANA_PUBLIC_URL", "http://localhost:3000")))


class ConsoleRequest(BaseModel):
    line: str


class KafkaEngine(Engine):
    name = "kafka"
    run_kinds = ("code", "config", "task")
    checks = checks

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        s = self.settings
        self.s = KafkaSettings(port=s.port, runner_url=s.runner_url, run_timeout=s.run_timeout, environment=s.environment)
        self.store = Store()
        self.admin = KafkaAdmin(self.s.bootstrap, self.s.admin_user, self.s.admin_password)
        self.lc = Lifecycle(self.admin, self.store, self.s, self.http)
        self.tasks: list[asyncio.Task] = []
        self._metrics = ""
        self._rebalances: dict[str, int] = {}
        self._last_assignment: dict[str, list] = {}

    # ------------------------------------------------------------ lifecycle
    async def startup(self) -> None:
        if self.settings.environment == "unit":
            return
        self.tasks.append(asyncio.create_task(self.lc.sweep()))
        self.tasks.append(asyncio.create_task(self.export()))

    async def shutdown(self) -> None:
        for t in self.tasks:
            t.cancel()
        for run in list(self.store.runs.values()) if hasattr(self.store, "runs") else []:
            for proc in run.seeded.pop("_procs", []):
                holder.stop(proc)
        self.admin.close()

    # ------------------------------------------------------------ the scenario exporter
    async def export(self) -> None:
        """Gauges for the scenario's topics and groups (everything outside ``run-*``), every 5 s."""
        await asyncio.sleep(3)
        while True:
            try:
                self._metrics = await self.collect_metrics()
            except Exception as e:
                log.debug("kafka exporter: %s", e)
            await asyncio.sleep(5)

    async def collect_metrics(self) -> str:
        lines = [
            "# HELP kafka_partition_high_watermark Log end offset (high watermark) of a partition.", "# TYPE kafka_partition_high_watermark gauge",
            "# HELP kafka_partition_last_stable_offset Last stable offset: read_committed consumers cannot read past it.", "# TYPE kafka_partition_last_stable_offset gauge",
            "# HELP kafka_partition_log_start_offset First offset still in the log.", "# TYPE kafka_partition_log_start_offset gauge",
            "# HELP kafka_partition_isr Replicas in sync for a partition.", "# TYPE kafka_partition_isr gauge",
            "# HELP kafka_group_committed_offset Offset a consumer group committed for a partition.", "# TYPE kafka_group_committed_offset gauge",
            "# HELP kafka_group_lag High watermark minus the group's committed offset.", "# TYPE kafka_group_lag gauge",
            "# HELP kafka_group_members Members currently in a consumer group.", "# TYPE kafka_group_members gauge",
            "# HELP kafka_group_rebalances_total Assignment changes the exporter observed (sampled every 5 s).", "# TYPE kafka_group_rebalances_total counter",
        ]
        topics = await self.admin.topics()
        scen = {n: t for n, t in topics.items() if not n.startswith(("run-", "_", "__")) and not n.startswith("benchtop-")}
        ends: dict[str, dict[int, int]] = {}
        for name, t in scen.items():
            try:
                end = await self.admin.offsets(name, "latest")
                lso = await self.admin.offsets(name, "latest", committed=True)
                start = await self.admin.offsets(name, "earliest")
            except Exception:
                continue
            ends[name] = end
            for p, info in t["partitions"].items():
                lab = f'topic="{name}",partition="{p}"'
                lines += [f"kafka_partition_high_watermark{{{lab}}} {end.get(p, 0)}", f"kafka_partition_last_stable_offset{{{lab}}} {lso.get(p, 0)}",
                          f"kafka_partition_log_start_offset{{{lab}}} {start.get(p, 0)}", f"kafka_partition_isr{{{lab}}} {len(info['isr'])}"]
        for g in await self.admin.groups():
            gid = g["group"]
            if gid.startswith(("run-", "benchtop-", "connect-run-")):
                continue
            try:
                com = await self.admin.committed(gid)
                desc = await self.admin.describe_group(gid)
            except Exception:
                continue
            lines.append(f'kafka_group_members{{group="{gid}",state="{desc["state"].lower()}"}} {len(desc["members"])}')
            a = sorted((m["client_id"], tuple(m["assignment"])) for m in desc["members"])
            if gid in self._last_assignment and a != self._last_assignment[gid]:
                self._rebalances[gid] = self._rebalances.get(gid, 0) + 1
            self._last_assignment[gid] = a
            lines.append(f'kafka_group_rebalances_total{{group="{gid}"}} {self._rebalances.get(gid, 0)}')
            for (t, p), off in com.items():
                if t not in ends:
                    continue
                lab = f'group="{gid}",topic="{t}",partition="{p}"'
                lines += [f"kafka_group_committed_offset{{{lab}}} {off}", f"kafka_group_lag{{{lab}}} {max(0, ends[t].get(p, 0) - off)}"]
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------------ meta
    def meta(self) -> dict:
        return super().meta() | {"grafana_url": self.s.grafana_url}

    async def health(self) -> dict:
        async def cluster() -> dict:
            try:
                return {"ok": True, "detail": await asyncio.wait_for(self.admin.ping(), timeout=5)}
            except Exception as e:
                return {"ok": False, "detail": f"Kafka unreachable ({type(e).__name__})"}

        base, cl, run = await asyncio.gather(super().health(), cluster(), self.runner_health())
        return base | {"cluster": cl, "runner": run}

    def lesson_extras(self, lesson: Lesson) -> dict:
        if lesson.kind not in self.run_kinds:
            return {"env": {}}
        fake = Run(id="<id>", lesson=lesson.id, code="")
        fake.password = "<password>"
        for t in (lesson.meta.get("kafka") or {}).get("topics", []):
            fake.topics[t["name"]] = f"run-<id>.{t['name']}"
        for g in (lesson.meta.get("kafka") or {}).get("groups", []):
            n = g["name"] if isinstance(g, dict) else g
            fake.groups[n] = f"run-<id>.{n}"
        e = self.lc.env(fake, lesson)
        e["KAFKALAB_SINK_URL"] = f"{self.s.runner_api}/api/kafka/sink/<token>"
        return {"env": e, "language": (lesson.meta.get("runtime") or {}).get("language", "json" if lesson.kind == "config" else "python")}

    # ------------------------------------------------------------ runs
    def active_for(self, user_id: str) -> bool:
        return self.store.active_for(user_id) is not None

    async def start_run(self, lesson: Lesson, code: str, user) -> dict:
        if lesson.kind not in self.run_kinds:
            raise HTTPException(400, "This lesson has nothing to run.")
        run = self.store.create(lesson.id, code, user.id)
        asyncio.create_task(self.drive(run, lesson))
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

    async def drive(self, run: Run, lesson: Lesson) -> None:
        rt = lesson.meta.get("runtime") or {}
        run.status = "running"
        run.emit("status")
        try:
            await self.lc.setup(run, lesson)
        except Exception as e:
            log.exception("setup failed for %s", run.id)
            self.say(run, f"Could not prepare the cluster for this run: {e}. Is Kafka up?")
            run.exit_code, run.status = -1, "error"
            run.ended_at = time.time()
            run.emit("status")
            return
        names = ", ".join(run.short(t) for t in run.topics.values()) or "none"
        self.say(run, f"user {run.user} ready; topics: {names}")
        watchers = [asyncio.create_task(self.watch_group(run, g)) for g in (lesson.meta.get("kafka") or {}).get("watch", [])]
        side = [asyncio.create_task(self.side_effects(run, lesson))]
        run.started_at = time.time()
        try:
            if lesson.kind == "config":
                await self.run_connector(run, lesson)
            else:
                await self.run_programs(run, lesson, rt)
        except Exception as e:  # runner crashed
            log.exception("run %s failed", run.id)
            self.say(run, f"Runner error: {e}")
            run.exit_code = -1
        await asyncio.sleep(float((lesson.meta.get("kafka") or {}).get("settle_s", 0.5)))
        for t in watchers + side:
            t.cancel()
        run.ended_at = time.time()
        run.status = "collecting"
        run.emit("status")
        await self.collect(run, lesson)

    async def run_programs(self, run: Run, lesson: Lesson, rt: dict) -> None:
        """Start the program; ``instances`` copies at once; after a ``crash`` (SIGKILL at
        ``after_s``) start it again; with ``restarts: N`` set, any exit while restarts remain
        starts it again (a crash alone restarts only the killed program)."""
        language = rt.get("language", "shell" if lesson.kind == "task" else "python")
        timeout = min(float(rt.get("timeout", self.settings.run_timeout)), max(self.settings.run_timeout * 3, 120))
        env_ = self.lc.env(run, lesson)
        files = self.lc.files(run, lesson)
        mem = int(rt.get("memory_mb", 1024 if language == "java" else 768))
        instances = int(rt.get("instances", 1))
        crash = rt.get("crash") or {}
        restarts = int(rt.get("restarts", 0))
        stagger = float(rt.get("stagger_s", 0))

        async def one(instance: int) -> None:
            attempt = 1
            while True:
                e = env_ | {"KAFKALAB_ATTEMPT": str(attempt), "KAFKALAB_INSTANCE": str(instance)}
                kill = float(crash["after_s"]) if crash and attempt == 1 and instance in crash.get("instances", [1]) else None
                tag = f"[{instance}] " if instances > 1 else ""
                kw = dict(timeout=timeout, auto_instrument=False, files=files, language=language, kill_after_s=kill, memory_mb=mem)
                events = (runner.execute_remote(self.settings.runner_url, run.code, e, **kw) if self.settings.runner_url
                          else runner.execute_local(run.code, e, **kw))
                code = None
                async for ev in events:
                    if ev["type"] == "output":
                        line = {"stream": ev["stream"], "text": tag + ev["text"], "t": run.ms()}
                        if len(run.output) < 5000:
                            run.output.append(line)
                            run.emit("output", line)
                    elif ev["type"] == "start":
                        self.say(run, f"{tag}$ {ev['command']}" + (f"   (start {attempt})" if attempt > 1 else ""))
                    elif ev["type"] == "exit":
                        code = ev["code"]
                        run.duration_ms = ev["duration_ms"]
                run.exit_codes.append(code if code is not None else -1)
                if not (kill is not None and code == -9) and attempt > restarts:
                    return
                attempt += 1
                await asyncio.sleep(float(rt.get("restart_delay_s", 1)))
                self.say(run, f"{tag}restarting the program")

        async def staggered(i: int) -> None:
            await asyncio.sleep(stagger * (i - 1))
            await one(i)

        await asyncio.gather(*(staggered(i) for i in range(1, instances + 1)))
        run.exit_code = run.exit_codes[-1] if run.exit_codes else -1

    async def side_effects(self, run: Run, lesson: Lesson) -> None:
        """What the lab does while the program runs: produce more records, join a group
        as an extra member (a rebalance), add partitions, change a topic's config. (Kafka
        4.3 caps ``min.insync.replicas`` at the replica count, so raising it above that does
        not make acks=all writes fail; a ``quota`` step is the per-run slow broker.)"""
        spec = lesson.meta.get("kafka") or {}
        steps = sorted(spec.get("during", []), key=lambda s: float(s.get("at_s", 0)))
        t0 = time.monotonic()
        for step in steps:
            await asyncio.sleep(max(0, float(step.get("at_s", 0)) - (time.monotonic() - t0)))
            try:
                if "produce" in step:
                    p = step["produce"]
                    recs = self.lc.seed_records(p | {"name": p["topic"] + f"-during-{step.get('at_s')}"}, run, lesson)
                    await self.admin.produce(run.topic(p["topic"]), recs)
                    self.say(run, f"the lab produced {len(recs)} record(s) to {p['topic']}")
                elif "join" in step:
                    asyncio.create_task(self.lab_member(run, step["join"]))
                elif "add_partitions" in step:
                    a = step["add_partitions"]
                    await self.admin.add_partitions(run.topic(a["topic"]), int(a["total"]))
                    self.say(run, f"the lab grew {a['topic']} to {a['total']} partitions")
                elif "quota" in step:
                    # Throttle this run's user (e.g. producer_byte_rate) or, with null, lift it:
                    # a slow broker for this run only, which makes short delivery timeouts expire.
                    q = step["quota"]
                    await self.lc.set_quota(run, q)
                    self.say(run, (q or {}).get("say") or ("the lab throttles your user" if q else "the lab lifts the throttle"))
                elif "topic_config" in step:
                    a = step["topic_config"]
                    await self.admin.alter_topic_config(run.topic(a["topic"]), a.get("set"), a.get("delete"))
                    self.say(run, a.get("say") or f"the lab changed {a['topic']}'s config: {a.get('set') or ''} {a.get('delete') or ''}".strip())
            except Exception as e:
                self.say(run, f"lab step failed: {e}")

    async def lab_member(self, run: Run, spec: dict) -> None:
        """Join the run's group as one more member for ``hold_s`` seconds: a real rebalance."""
        g = run.group(spec.get("group"))
        topics = [run.topic(t) for t in spec.get("topics", list(run.topics))]
        self.say(run, f"a new member joins {run.short(g)} (rebalance)")
        conf = self.lc.client_conf(run) | {"group.id": g, "client.id": "lab-member", "enable.auto.commit": False,
                                           "partition.assignment.strategy": spec.get("assignor", "range"),
                                           "auto.offset.reset": "latest"} | ({"group.protocol": "consumer"} if spec.get("protocol") == "consumer" else {})
        if spec.get("protocol") == "consumer":
            conf.pop("partition.assignment.strategy")
        hold = float(spec.get("hold_s", 5))
        proc = await holder.start(conf, {"mode": "member", "topics": topics, "hold_s": hold}, wait_s=hold + 30)
        run.seeded.setdefault("_procs", []).append(proc)
        await proc.wait()
        self.say(run, f"the lab's member left {run.short(g)}")

    async def watch_group(self, run: Run, group: str) -> None:
        g = run.group(group)
        snaps = run.history.setdefault(g, [])
        while True:
            try:
                d = await self.admin.describe_group(g)
                snap = {"t": run.ms(), "state": d["state"], "members": d["members"]}
                if not snaps or [(m["id"], m["assignment"]) for m in snaps[-1]["members"]] != [(m["id"], m["assignment"]) for m in d["members"]] or snaps[-1]["state"] != d["state"]:
                    snaps.append(snap)
                    run.emit("history")
            except Exception:
                pass
            await asyncio.sleep(0.4)

    # ------------------------------------------------------------ Connect (config lessons)
    async def run_connector(self, run: Run, lesson: Lesson) -> None:
        """POST the learner's connector config to the worker, as the run: the name, topics and
        files are scoped to the run, and the connector's clients use the run's credentials."""
        try:
            cfg = json.loads(run.code)
        except ValueError as e:
            self.say(run, f"The config is not valid JSON: {e}", "stderr")
            run.exit_code = 1
            return
        if isinstance(cfg, dict) and "config" in cfg and isinstance(cfg["config"], dict):
            cfg = cfg["config"]
        cfg = {k: str(v) for k, v in cfg.items()}
        name = run.prefix + (lesson.meta.get("kafka") or {}).get("connector", "connector")
        for k in ("topic", "topics", "errors.deadletterqueue.topic.name"):
            if cfg.get(k):
                cfg[k] = ",".join(t.strip() if t.strip().startswith(run.prefix) else run.prefix + t.strip() for t in cfg[k].split(","))
        self.lc.run_dir(run)  # the worker writes and reads files here
        if "file" in cfg:
            base = cfg["file"].rsplit("/", 1)[-1]
            cfg["file"] = f"{self.s.connect_files_remote}/{run.user}/{base}"
        jaas = f'org.apache.kafka.common.security.scram.ScramLoginModule required username="{run.user}" password="{run.password}";'
        for side in ("producer", "consumer", "admin"):
            cfg |= {f"{side}.override.sasl.jaas.config": jaas, f"{side}.override.security.protocol": "SASL_PLAINTEXT", f"{side}.override.sasl.mechanism": "SCRAM-SHA-512"}
        cfg.setdefault("tasks.max", "1")
        # A sink's group is connect-<name> by default, outside the run's ACLs: keep it inside.
        cfg.setdefault("consumer.override.group.id", f"{run.prefix}connect-{run.short(name)}")
        self.say(run, f"$ PUT /connectors/{run.short(name)}/config")
        r = await self.http.put(f"{self.s.connect_url}/connectors/{name}/config", json=cfg, timeout=30)
        run.connectors.append(name)
        if r.status_code >= 400:
            msg = (r.json() if r.headers.get("content-type", "").startswith("application/json") else {}).get("message", r.text)[:600]
            self.say(run, f"The worker rejected the config (HTTP {r.status_code}): {msg}", "stderr")
            run.exit_code = 1
            return
        self.say(run, f"connector {run.short(name)} created; waiting for it to work")
        wait = float((lesson.meta.get("runtime") or {}).get("timeout", 15))
        deadline = time.time() + wait
        last, since = None, time.time()
        while time.time() < deadline:
            await asyncio.sleep(1)
            st = await self.http.get(f"{self.s.connect_url}/connectors/{name}/status", timeout=10)
            if st.status_code == 200:
                j = st.json()
                state = (j["connector"]["state"], tuple(t["state"] for t in j.get("tasks", [])))
                if state != last:
                    self.say(run, f"connector {state[0]}, tasks {', '.join(state[1]) or 'none yet'}")
                    last, since = state, time.time()
                # Settled: the tasks failed, or everything has been running for a while.
                if state[1] and ("FAILED" in state[1] or (all(t == "RUNNING" for t in state[1]) and time.time() - since >= float(
                        (lesson.meta.get("kafka") or {}).get("connector_settle_s", 8)))):
                    break
        run.exit_code = 0

    # ------------------------------------------------------------ grading
    async def collect(self, run: Run, lesson: Lesson) -> None:
        lesson_checks = [c for c in lesson.checks() if c["type"] not in checks.DEFERRED]
        ctx = {"lc": self.lc, "lesson": lesson, "output": run.output, "exit_code": run.exit_code, "exit_codes": run.exit_codes, "duration_ms": run.duration_ms, "collecting": True}
        run.checks = await checks.evaluate(lesson_checks, run, ctx)
        run.emit("status")
        ctx["collecting"] = False
        wait = float((lesson.meta.get("kafka") or {}).get("check_wait_s", 0))
        deadline = time.time() + wait
        while True:
            try:
                run.checks = await checks.evaluate(lesson_checks, run, ctx)
            except Exception as e:
                log.exception("collect failed for %s", run.id)
                self.say(run, f"Could not read the cluster after the run: {e}")
            if time.time() >= deadline or all(c["status"] == checks.PASS for c in run.checks):
                break
            run.emit("status")
            await asyncio.sleep(2)
        try:
            run.cluster_view = await self.lc.snapshot(run)
        except Exception as e:
            log.warning("snapshot failed for %s: %s", run.id, e)
        run.status = "done" if run.exit_code == 0 or lesson.kind == "config" else "error"
        run.emit("status")
        await self.save(run)

    async def run_events(self, run: Run, request: Request) -> StreamingResponse:
        async def stream():
            q = run.subscribe()
            try:
                yield sse("snapshot", run.full())
                dirty_status = dirty_sink = False
                last = 0.0
                while True:
                    try:
                        kind, data = await asyncio.wait_for(q.get(), timeout=0.25)
                        if kind == "output":
                            yield sse("output", data)
                        elif kind in ("sink", "history"):
                            dirty_sink = True
                        elif kind == "status":
                            dirty_status = True
                    except asyncio.TimeoutError:
                        pass
                    now = time.monotonic()
                    if dirty_sink and now - last > 0.5:
                        yield sse("sink", {"sink": run.sink[-200:], "sink_rows": len(run.sink), "history": run.history_view()})
                        dirty_sink, last = False, now
                    if dirty_status:
                        yield sse("status", run.summary())
                        dirty_status = False
                    if await request.is_disconnected():
                        break
                    if run.status in ("done", "error") and q.empty():
                        yield sse("sink", {"sink": run.sink[-200:], "sink_rows": len(run.sink), "history": run.history_view()})
                        yield sse("cluster", run.cluster_view)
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

        @app.post("/api/kafka/sink/{token}", include_in_schema=False)
        async def sink_write(token: str, request: Request) -> JSONResponse:
            """Rows a run's program stores (``kafkalab.sink``). The token is the capability."""
            run = store.by_token(token)
            if not run or run.status not in ("running", "collecting"):
                raise HTTPException(404, "Unknown or finished run")
            body = await request.json()
            if len(run.sink) < MAX_SINK:
                run.sink.append({"row": body.get("row"), "attempt": body.get("attempt", 1), "instance": body.get("instance", 1), "t": run.ms()})
                run.emit("sink")
            return JSONResponse({"ok": True, "rows": len(run.sink)})

        @app.post("/api/kafka/txn-abort/{token}", include_in_schema=False)
        async def txn_abort(token: str, request: Request) -> dict:
            """``kafka-transactions.sh abort`` from a run's shell script (see console.abort_for_run)."""
            run = store.by_token(token)
            if not run or run.status not in ("running", "collecting"):
                raise HTTPException(404, "Unknown or finished run")
            argv = (await request.json()).get("argv") or []
            if "abort" not in argv:
                raise HTTPException(400, "Only abort goes through the lab")
            out = await kconsole.abort_for_run([str(a) for a in argv], run.prefix, s)
            run.output.append({"stream": "system", "text": f"lab: ran kafka-transactions.sh abort as admin ({'ok' if out['ok'] else 'failed'})", "t": run.ms()})
            return out

        @app.get("/api/kafka/sink/{token}", include_in_schema=False)
        async def sink_read(token: str) -> dict:
            run = store.by_token(token)
            if not run:
                raise HTTPException(404, "Unknown run")
            return {"rows": run.sink}

        @app.post("/api/kafka/stats/{token}", include_in_schema=False)
        async def stats_write(token: str, request: Request) -> JSONResponse:
            run = store.by_token(token)
            if not run or run.status not in ("running", "collecting"):
                raise HTTPException(404, "Unknown or finished run")
            try:
                st = json.loads(await request.body())
            except ValueError:
                raise HTTPException(400, "Statistics must be JSON")
            if len(run.stats) >= MAX_STATS:
                run.stats.pop(0)
            run.stats.append(st)
            return JSONResponse({"ok": True})

        @app.get("/api/kafka/metrics", include_in_schema=False)
        async def metrics() -> PlainTextResponse:
            return PlainTextResponse(self._metrics, media_type="text/plain; version=0.0.4")

        def console_lesson(pack: str, slug: str) -> Lesson:
            found = catalog.lesson(f"{pack}/{slug}")
            if not found or found[0].id != cid:
                raise HTTPException(404, f"No Kafka lesson {pack}/{slug}")
            lesson = found[1]
            if not lesson.meta.get("console"):
                raise HTTPException(400, "This lesson has no console.")
            return lesson

        # Course-scoped: the S3 engine owns the generic /api/lessons/.../console path.
        @app.post(f"/api/courses/{cid}/lessons/{{pack}}/{{slug}}/console")
        async def console(pack: str, slug: str, req: ConsoleRequest) -> dict:
            console_lesson(pack, slug)
            return await kconsole.run_line(req.line, s, self.http)

        @app.get(f"/api/courses/{cid}/runs/{{run_id}}/cluster")
        async def run_cluster(run_id: str, request: Request) -> dict:
            run = store.get(run_id)
            if not run or (run.user_id != request.state.user.id and request.state.user.role != "admin"):
                raise HTTPException(404, "Unknown run")
            return run.cluster_view or await self.lc.snapshot(run)


__all__ = ["KafkaEngine", "encode", "render"]
