"""The life of one code run against the real cluster.

1. setup: a fresh vhost ``run-<id>`` and a user that can only reach it; the
   lesson's starting topology and messages are declared in it.
2. during: the program runs while the lab watches the vhost every second
   (peaks: connections, unacked, queue depth) and fires the lesson's timed
   actions (publish more, close connections, restart a node...).
3. collect: wait for the broker's statistics to catch up, snapshot the vhost,
   drain the queues a check will read.
4. cleanup: the vhost is deleted after a grace period, so the learner can
   still look at it in the management UI.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from .broker import Broker, bulk_publish
from .events import Tracer
from .store import Run

log = logging.getLogger("benchtop.rabbitmq.runs")

KEEP_VHOST_S = 600


def expand_messages(spec: dict) -> list[dict]:
    """``publish`` entries in front matter: one message, or ``count`` of them from a template.

    A template is a JSON-able object whose string values may use ``{i}`` (0-based),
    ``{n}`` (1-based) and ``{key}`` (``keys[i % len(keys)]``)."""
    count = int(spec.get("count", 1))
    keys = spec.get("keys") or [""]
    out = []
    for i in range(count):
        def fill(v: Any) -> Any:
            if isinstance(v, str):
                return v.replace("{i}", str(i)).replace("{n}", str(i + 1)).replace("{key}", str(keys[i % len(keys)]))
            if isinstance(v, dict):
                return {k: fill(x) for k, x in v.items()}
            if isinstance(v, list):
                return [fill(x) for x in v]
            return v
        body = spec.get("body", "")
        if "json" in spec:
            j = fill(spec["json"])
            # numbers written as "{i}" become ints
            j = {k: (int(v) if isinstance(v, str) and v.lstrip("-").isdigit() and k in spec.get("ints", ["seq", "n", "i"]) else v) for k, v in j.items()} if isinstance(j, dict) else j
            body = json.dumps(j)
        else:
            body = fill(body)
        props = fill(spec.get("properties") or {})
        out.append({"exchange": spec.get("exchange", ""), "routing_key": fill(spec.get("routing_key", "")), "body": body, "properties": props})
    return out


class Lifecycle:
    def __init__(self, broker: Broker, settings, controller=None):
        self.broker = broker
        self.settings = settings
        self.controller = controller
        self.cleanup_at: dict[str, float] = {}

    # ------------------------------------------------------------ setup
    async def setup(self, run: Run, lesson) -> None:
        b = lesson.meta.get("broker") or {}
        trace = bool(b.get("trace", True))
        run.password = await self.broker.create_vhost(run.vhost, run.user, tracing=trace)
        spec = b.get("setup") or {}
        await apply_topology(self.broker, run.vhost, spec)
        if trace:
            run.tracer = Tracer(self.settings.amqp_host, self.settings.amqp_port, run.vhost, self.settings.mgmt_user, self.settings.mgmt_password)
            run.tracer.start()
            await asyncio.to_thread(run.tracer.ready.wait, 10)
        msgs = [m for p in spec.get("publish", []) for m in expand_messages(p)]
        if msgs:
            await self.lab_publish(run, msgs)
        run.ledger_rules = dict(lesson.meta.get("ledger") or {})

    async def lab_publish(self, run: Run, msgs: list[dict]) -> None:
        """The lab publishes as its own user, so traces tell its messages from the learner's."""
        await asyncio.to_thread(bulk_publish, self.settings.amqp_host, self.settings.amqp_port, run.vhost, self.settings.mgmt_user, self.settings.mgmt_password, msgs)

    def env(self, run: Run, lesson) -> dict[str, str]:
        host = self.settings.runner_amqp_host
        nodes = ",".join(f"{n}:5672" for n in self.settings.nodes)
        env = {
            "AMQP_URL": f"amqp://{run.user}:{run.password}@{host}:5672/{run.vhost}",
            "AMQP_NODES": nodes,
            "AMQP_USER": run.user,
            "AMQP_PASSWORD": run.password,
            "RUN_VHOST": run.vhost,
            "LEDGER_URL": f"{self.settings.ledger_base.rstrip('/')}/ledger/{run.id}",
        }
        rt = lesson.meta.get("runtime") or {}
        env |= {k: str(v) for k, v in (rt.get("env") or {}).items()}
        return env

    # ------------------------------------------------------------ during
    async def watch(self, run: Run, lesson, stop: asyncio.Event) -> None:
        """Poll the vhost while the program runs, and fire timed actions."""
        actions = sorted((lesson.meta.get("broker") or {}).get("during") or [], key=lambda a: float(a.get("at_s", 0)))
        started = time.monotonic()
        while not stop.is_set():
            elapsed = time.monotonic() - started
            while actions and float(actions[0].get("at_s", 0)) <= elapsed:
                a = actions.pop(0)
                try:
                    await self.act(run, a)
                except Exception as e:
                    log.warning("action %s failed: %s", a, e)
                    run.output.append({"stream": "system", "text": f"(lab action {a.get('action')} failed: {e})"})
            try:
                run.observe(await self.broker.snapshot(run.vhost))
            except Exception as e:
                log.debug("live snapshot failed: %s", e)
            try:
                await asyncio.wait_for(stop.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                pass

    async def act(self, run: Run, a: dict) -> None:
        kind = a.get("action")
        note = a.get("say")
        if kind == "publish":
            await self.lab_publish(run, expand_messages(a))
        elif kind == "close_connections":
            await self.broker.close_connections(run.vhost, a.get("reason", "closed by the lab: simulating a network blip"))
        elif kind == "policy":
            await self.broker.set_policy(run.vhost, a["name"], a["pattern"], a["definition"], a.get("priority", 0), a.get("apply_to", "queues"))
        elif kind == "delete_queue":
            await self.broker.delete(f"/queues/{run.vhost}/{a['queue']}")
        elif kind in ("fault", "node") and self.controller:
            await self.controller.node_action(a["op"], a["node"])
        elif kind == "ledger":
            run.ledger_rules |= a.get("rules", {})
        if note:
            line = {"stream": "system", "text": f"lab: {note}", "t": run.ms()}
            run.output.append(line)
            run.emit("output", line)

    # ------------------------------------------------------------ collect
    async def collect(self, run: Run, lesson) -> None:
        b = lesson.meta.get("broker") or {}
        # Channel stats reach the vhost totals on the next collection tick (1 s in the lab).
        await asyncio.sleep(float(b.get("settle_s", 1.5)))
        if run.tracer is not None:
            await asyncio.to_thread(run.tracer.stop)
            run.trace = run.tracer.records
        snap = await self.broker.snapshot(run.vhost)
        # Queues that only existed while the program ran (exclusive, auto-delete) still count.
        names = {q["name"] for q in snap["queues"]}
        for q in (run.live or {}).get("queues", []):
            if q["name"] not in names:
                snap["queues"].append(q | {"state": "deleted", "deleted": True})
        run.snapshot = snap
        drain = b.get("drain", "all")
        queues = [q["name"] for q in snap["queues"] if not q.get("deleted")] if drain == "all" else list(drain or [])
        for qn in queues:
            try:
                run.messages[qn] = await self.broker.drain(run.vhost, qn)
            except Exception as e:
                log.debug("drain %s failed: %s", qn, e)
                continue
            # The management API's message counts can lag a second or two behind requeues and
            # rejects; once the program has exited, the drained count is the truth.
            if len(run.messages[qn]) < 2000:
                for q in snap["queues"]:
                    if q["name"] == qn and not q.get("deleted"):
                        q["messages"] = q["ready"] = len(run.messages[qn])
                        q["unacked"] = 0
        try:
            run.nodes = await self.broker.nodes()
        except Exception:
            pass
        self.cleanup_at[run.vhost] = time.time() + (5 if self.settings.environment == "test" else KEEP_VHOST_S)
        run.emit("broker")

    async def sweep(self) -> None:
        """Delete run vhosts whose grace period is over (and orphans from a restart)."""
        while True:
            await asyncio.sleep(30)
            now = time.time()
            for vh, at in list(self.cleanup_at.items()):
                if at <= now:
                    self.cleanup_at.pop(vh, None)
                    await self.broker.delete_vhost(vh, vh)
            try:
                for v in await self.broker.get("/vhosts") or []:
                    name = v["name"]
                    if name.startswith("run-") and name not in self.cleanup_at and not self._active(name):
                        self.cleanup_at[name] = now + KEEP_VHOST_S
            except Exception:
                pass

    def _active(self, vhost: str) -> bool:
        return vhost in getattr(self, "active", set())


async def apply_topology(broker: Broker, vhost: str, spec: dict) -> None:
    for x in spec.get("exchanges", []):
        await broker.declare_exchange(vhost, x["name"], x.get("type", "direct"), x.get("durable", True), x.get("arguments"))
    for q in spec.get("queues", []):
        await broker.declare_queue(vhost, q["name"], q.get("durable", True), q.get("arguments"), q.get("node"))
    for bnd in spec.get("bindings", []):
        await broker.bind(vhost, bnd["source"], bnd["destination"], bnd.get("routing_key", ""), bnd.get("arguments"), "e" if bnd.get("destination_type") == "exchange" else "q")
    for p in spec.get("policies", []):
        await broker.set_policy(vhost, p["name"], p["pattern"], p["definition"], p.get("priority", 0), p.get("apply_to", "queues"))
