"""redislab: real Redis sandboxes, one per run.

Every code run gets Redis processes of its own, in the shape its lesson asks
for, so learners can FLUSHALL, CONFIG SET and fail over without touching anyone
else:

* ``standalone``  one server
* ``replicated``  a primary and N replicas
* ``sentinel``    a primary, two replicas and three Sentinels (quorum 2)
* ``cluster``     a Redis Cluster: three primaries, three replicas, 16384 slots
* ``sites``       two sites. ``mode: replica``: site-b replicates site-a over a
                  WAN link with its own latency (open-source Redis's real
                  cross-site option). ``mode: active``: both sites take writes
                  and a sync agent ships each site's writes to the other after
                  the WAN delay (a *simulation* of active-active replication:
                  last writer wins per key; counters can merge their deltas).

Each client-facing port is a tap (``tap.py``) in front of the real node, which
records commands and is where network faults are applied. Nodes are child
processes of this service, so the same code runs under Compose and on
OpenShift: no Docker socket, no Kubernetes API.

The lab is the course's controller: the engine asks it, over HTTP, for a
fixed set of operations (create, destroy, kill, start, pause, resume, cut,
isolate, delay, heal, failover, migrate a slot, WAN settings). Nothing else
touches the processes.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import hashlib
import json
import logging
import os
import secrets
import shutil
import signal
import socket
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import redis.asyncio as aioredis

from ...config import env
from .tap import Conn, Front

log = logging.getLogger("benchtop.redis.lab")

MAX_RECORDS = 20000
TOPOLOGIES = ("standalone", "replicated", "sentinel", "cluster", "sites")
MODULES = ("rejson.so", "redisearch.so", "redisbloom.so", "redistimeseries.so")


def _bin_dir() -> Path:
    return Path(env("BENCHTOP_REDIS_BIN_DIR", "/usr/local/bin"))


def _modules_dir() -> Path:
    return Path(env("BENCHTOP_REDIS_MODULES_DIR", "/usr/local/lib/redis/modules"))


@dataclass
class LabSettings:
    # What the runner and the engine use to reach sandbox ports (a host name or IP).
    host: str = field(default_factory=lambda: env("BENCHTOP_REDISLAB_HOST", "127.0.0.1"))
    bind: str = field(default_factory=lambda: env("BENCHTOP_REDISLAB_BIND", "0.0.0.0"))
    ports: tuple[int, int] = field(default_factory=lambda: tuple(int(x) for x in env("BENCHTOP_REDISLAB_PORTS", "21000-23999").split("-")))  # taps (learner-facing)
    node_ports: tuple[int, int] = field(default_factory=lambda: tuple(int(x) for x in env("BENCHTOP_REDISLAB_NODE_PORTS", "24000-27999").split("-")))  # real nodes
    data_dir: Path = field(default_factory=lambda: Path(env("BENCHTOP_REDISLAB_DIR", tempfile.gettempdir())) / "redislab")
    max_sandboxes: int = field(default_factory=lambda: int(env("BENCHTOP_REDISLAB_MAX", "60")))
    per_owner: int = field(default_factory=lambda: int(env("BENCHTOP_REDISLAB_PER_OWNER", "2")))
    idle_s: float = field(default_factory=lambda: float(env("BENCHTOP_REDISLAB_IDLE_S", "1200")))
    maxmemory: str = field(default_factory=lambda: env("BENCHTOP_REDISLAB_MAXMEMORY", "64mb"))


class LabError(Exception):
    pass


def expand_seed(item) -> list[list[str]]:
    """A seed entry is a command (a list) or a generator (a dict with ``gen``)."""
    if isinstance(item, list):
        return [[str(x) for x in item]]
    if not isinstance(item, dict):
        raise LabError(f"bad seed entry {item!r}")
    g = item.get("gen")
    n = int(item.get("count", 1))
    if g == "strings":  # pattern "user:{i}", value "v{i}", optional ttl
        out = []
        for i in range(n):
            cmd = ["SET", item["pattern"].format(i=i), str(item.get("value", "{i}")).format(i=i)]
            if item.get("ttl"):
                cmd += ["EX", str(item["ttl"])]
            out.append(cmd)
        return out
    if g == "hash":  # key, count fields "f{i}", value
        out, key, val = [], item["key"], str(item.get("value", "{i}"))
        for i in range(0, n, 1000):
            cmd = ["HSET", key]
            for j in range(i, min(n, i + 1000)):
                cmd += [f"f{j}", val.format(i=j)]
            out.append(cmd)
        return out
    if g == "zset":
        return [["ZADD", item["key"], str(i), str(item.get("member", "m{i}")).format(i=i)] for i in range(n)]
    if g == "list":
        return [["RPUSH", item["key"], str(item.get("value", "{i}")).format(i=i)] for i in range(n)]
    if g == "stream":  # key, count entries; group with `read` entries delivered to `consumer` and left pending
        key = item["key"]
        out = [["XADD", key, "*", *[str(x).format(i=i) for kv in (item.get("fields") or {"n": "{i}"}).items() for x in kv]] for i in range(n)]
        if item.get("group"):
            out.append(["XGROUP", "CREATE", key, item["group"], "0"])
            if item.get("read"):
                out.append(["XREADGROUP", "GROUP", item["group"], item.get("consumer", "worker-1"), "COUNT", str(item["read"]), "STREAMS", key, ">"])
        return out
    raise LabError(f"unknown seed generator {g!r}")


class Ports:
    """Hands out free TCP ports from a range (so a NetworkPolicy can allow exactly that range)."""

    def __init__(self, lo: int, hi: int):
        self.lo, self.hi, self.next = lo, hi, lo
        self.used: set[int] = set()

    def take(self, bind: str = "0.0.0.0") -> int:
        span = self.hi - self.lo + 1
        for _ in range(span):
            p = self.next
            self.next = self.lo + (self.next - self.lo + 1) % span
            if p in self.used:
                continue
            with socket.socket() as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind((bind, p))
                except OSError:
                    continue
            self.used.add(p)
            return p
        raise LabError("no free ports left in the lab's range")

    def give(self, *ports: int) -> None:
        for p in ports:
            self.used.discard(p)


@dataclass
class Node:
    name: str
    kind: str  # redis | sentinel
    role: str  # primary | replica | sentinel | site
    port: int  # real port
    front_port: int
    dir: Path
    conf: dict[str, Any]
    password: str
    proc: asyncio.subprocess.Process | None = None
    front: Front | None = None
    bus_port: int | None = None
    state: str = "stopped"  # running | stopped | paused | killed

    def conf_text(self) -> str:
        lines = []
        for k, v in self.conf.items():
            for item in (v if isinstance(v, list) else [v]):
                lines.append(f"{k} {item}" if item != "" else f'{k} ""')
        return "\n".join(lines) + "\n"

    async def start(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        conf = self.dir / ("sentinel.conf" if self.kind == "sentinel" else "redis.conf")
        if not conf.exists():  # a restart keeps the file, so CONFIG REWRITE survives as on a real server
            conf.write_text(self.conf_text())
        exe = _bin_dir() / ("redis-sentinel" if self.kind == "sentinel" else "redis-server")
        self.proc = await asyncio.create_subprocess_exec(str(exe), str(conf), cwd=str(self.dir), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
        deadline = time.time() + 10
        while time.time() < deadline:
            if self.proc.returncode is not None:
                raise LabError(f"{self.name} exited at start (code {self.proc.returncode}); see {self.dir}/log")
            try:
                c = self.client(timeout=0.5)
                await c.ping()
                await c.aclose()
                self.state = "running"
                return
            except Exception:
                await asyncio.sleep(0.03)
        raise LabError(f"{self.name} did not answer within 10 s")

    def client(self, timeout: float = 3, **kw) -> aioredis.Redis:
        return aioredis.Redis(host="127.0.0.1", port=self.port, password=self.password, socket_timeout=timeout, socket_connect_timeout=timeout, decode_responses=True, **kw)

    def signal(self, sig: int) -> None:
        if self.proc and self.proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                os.kill(self.proc.pid, sig)

    async def kill(self) -> None:
        if self.state == "paused":
            self.signal(signal.SIGCONT)
        self.signal(signal.SIGKILL)
        if self.proc:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self.proc.wait(), 5)
        self.state = "killed"

    def pause(self) -> None:
        self.signal(signal.SIGSTOP)
        self.state = "paused"

    def resume(self) -> None:
        self.signal(signal.SIGCONT)
        self.state = "running"

    def public(self, host: str) -> dict:
        f = self.front
        return {
            "name": self.name, "kind": self.kind, "role": self.role, "host": host, "port": self.front_port, "state": self.state,
            "faults": {"cut": f.cut, "isolated": f.isolated, "delay_ms": f.delay_ms, "internal_delay_ms": f.internal_delay_ms} if f else {},
        }


class SyncAgent:
    """Simulated active-active replication between two sites.

    Watches every write on each site (keyspace notifications), and after the
    WAN delay applies it on the other site, unless the other site wrote the
    same key later (last writer wins). Counters (INCRBY and friends) can be
    merged as deltas instead (``counters: merge``), the way a CRDT counter
    behaves; with ``counters: lww`` they are copied like any other value and
    concurrent increments are lost.

    This stands in for Redis Enterprise Active-Active, which open-source Redis
    does not have. Its conflict rules are simpler (one rule per key, by
    observed time); the lessons say so.
    """

    COUNTER_EVENTS = {"incrby", "decrby", "incrbyfloat"}
    DELETE_EVENTS = {"del", "expired", "evicted", "unlink"}

    def __init__(self, sandbox: "Sandbox", delay_ms: float, counters: str = "merge"):
        self.sb = sandbox
        self.delay_ms = delay_ms
        self.counters = counters
        self.cut = False
        self.tasks: list[asyncio.Task] = []
        self.last_local: dict[str, dict[str, float]] = {"site-a": {}, "site-b": {}}
        self.echo: dict[str, dict[str, list[float]]] = {"site-a": {}, "site-b": {}}  # writes we just applied there, per key
        self.local_writer: dict[str, dict[str, bool]] = {"site-a": {}, "site-b": {}}  # was the last write a client's on that site?
        self.known: dict[str, dict[str, float]] = {"site-a": {}, "site-b": {}}  # last counter value seen
        self.backlog: dict[str, list] = {"site-a": [], "site-b": []}  # held while the WAN is cut
        self.queues: dict[str, asyncio.Queue] = {"site-a": asyncio.Queue(), "site-b": asyncio.Queue()}
        self.stats = {"shipped": 0, "applied": 0, "conflicts": 0, "merged": 0}
        self.conflicts: list[dict] = []

    def other(self, site: str) -> str:
        return "site-b" if site == "site-a" else "site-a"

    async def start(self) -> None:
        for site in ("site-a", "site-b"):
            n = self.sb.nodes[site]
            c = n.client()
            await c.config_set("notify-keyspace-events", "KEA")
            await c.aclose()
            self.tasks.append(asyncio.create_task(self._watch(site)))
            self.tasks.append(asyncio.create_task(self._ship(self.other(site))))

    async def stop(self) -> None:
        for t in self.tasks:
            t.cancel()

    def set_cut(self, on: bool) -> None:
        self.cut = on
        if not on:
            for dest, items in self.backlog.items():
                for it in items:
                    self.queues[dest].put_nowait(it)
                items.clear()

    async def _watch(self, site: str) -> None:
        n = self.sb.nodes[site]
        while True:
            try:
                c = n.client(timeout=None)
                ps = c.pubsub()
                await ps.psubscribe("__keyevent@0__:*")
                reader = n.client()
                async for msg in ps.listen():
                    if msg.get("type") != "pmessage":
                        continue
                    event = msg["channel"].split(":", 1)[1]
                    key = msg["data"]
                    await self._observe(site, event, key, reader)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.debug("sync watch %s: %s", site, e)
                await asyncio.sleep(0.3)

    async def _observe(self, site: str, event: str, key: str, c: aioredis.Redis) -> None:
        now = time.time()
        if event in ("new",):
            return
        pending = self.echo[site].get(key)
        if pending and event not in self.COUNTER_EVENTS:
            while pending and now - pending[0] > 2.0:
                pending.pop(0)  # an apply that produced no notification
            if pending:
                pending.pop(0)
                return  # the agent's own write arriving back
        item: dict[str, Any] = {"origin": site, "key": key, "event": event, "t": now}
        if event in self.COUNTER_EVENTS and self.counters == "merge":
            raw = await c.get(key)
            try:
                val = float(raw) if raw is not None else 0.0
            except ValueError:
                val = 0.0
            delta = val - self.known[site].get(key, 0.0)
            self.known[site][key] = val
            if abs(delta) < 1e-12:
                return  # our own merged delta coming back, or nothing new
            item.update(kind="delta", delta=delta, integer=float(delta).is_integer() and event != "incrbyfloat")
        elif event in self.DELETE_EVENTS:
            item.update(kind="delete")
        else:
            item.update(kind="value")  # the value itself is read below with a binary client (DUMP)
        self.last_local[site][key] = now
        self.local_writer[site][key] = True
        self.stats["shipped"] += 1
        if item.get("kind") == "value":
            rc = aioredis.Redis(host="127.0.0.1", port=self.sb.nodes[site].port, password=self.sb.password, socket_timeout=3)
            try:
                item["dump"] = await rc.dump(key)
                item["pttl"] = await rc.pttl(key)
                if event in self.COUNTER_EVENTS:
                    v = await rc.get(key)
                    with contextlib.suppress(Exception):
                        self.known[site][key] = float(v)
            finally:
                await rc.aclose()
            if item["dump"] is None:
                item["kind"] = "delete"
        dest = self.other(site)
        due = now + self.delay_ms / 1000.0
        if self.cut:
            self.backlog[dest].append((due, item))
        else:
            self.queues[dest].put_nowait((due, item))

    async def _ship(self, dest: str) -> None:
        q = self.queues[dest]
        while True:
            due, item = await q.get()
            wait = due - time.time()
            if wait > 0:
                await asyncio.sleep(wait)
            if self.cut:
                self.backlog[dest].append((due, item))
                continue
            try:
                await self._apply(dest, item)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.debug("sync apply to %s failed: %s", dest, e)

    async def _apply(self, dest: str, item: dict) -> None:
        key = item["key"]
        n = self.sb.nodes[dest]
        if n.state != "running":
            self.backlog[dest].append((time.time(), item))
            return
        rc = aioredis.Redis(host="127.0.0.1", port=n.port, password=self.sb.password, socket_timeout=3)
        try:
            if item.get("kind") == "delta":
                if item["integer"]:
                    v = await rc.incrby(key, int(item["delta"]))
                else:
                    v = await rc.incrbyfloat(key, item["delta"])
                self.known[dest][key] = float(v)
                self.stats["merged"] += 1
                self.stats["applied"] += 1
                return
            local_t = self.last_local[dest].get(key, 0.0)
            if not self.local_writer[dest].get(key):
                local_t = 0.0  # the destination's last write was a copy from the origin: no conflict
            if local_t > item["t"]:
                # The destination wrote this key after the origin did: its write wins here,
                # and it is on its way to the origin too.
                self.stats["conflicts"] += 1
                if len(self.conflicts) < 200:
                    self.conflicts.append({"key": key, "t": item["t"], "kept": dest, "dropped": item["origin"], "event": item["event"]})
                return
            if local_t and item["t"] - local_t < (self.delay_ms / 1000.0) + 0.05:
                # Both sites wrote within one WAN delay of each other: a concurrent write. The origin wrote last.
                self.stats["conflicts"] += 1
                if len(self.conflicts) < 200:
                    self.conflicts.append({"key": key, "t": item["t"], "kept": item["origin"], "dropped": dest, "event": item["event"]})
            self.echo[dest].setdefault(key, []).append(time.time())
            if item.get("kind") == "delete":
                if not await rc.delete(key):
                    self.echo[dest][key].pop()  # nothing deleted, so no notification will come back
            else:
                ttl = item.get("pttl") or 0
                await rc.restore(key, max(0, ttl) if ttl and ttl > 0 else 0, item["dump"], replace=True)
                if item["event"] in self.COUNTER_EVENTS:
                    v = await rc.get(key)
                    with contextlib.suppress(Exception):
                        self.known[dest][key] = float(v)
            self.last_local[dest][key] = item["t"]
            self.local_writer[dest][key] = False
            self.stats["applied"] += 1
        finally:
            await rc.aclose()

    def public(self) -> dict:
        return {"delay_ms": self.delay_ms, "counters": self.counters, "cut": self.cut, "stats": dict(self.stats),
                "backlog": sum(len(v) for v in self.backlog.values()), "conflicts": self.conflicts[-50:]}


@dataclass
class Sandbox:
    id: str
    owner: str
    lesson: str
    topology: str
    spec: dict
    password: str
    root: Path
    lab: "Lab"
    nodes: dict[str, Node] = field(default_factory=dict)
    created: float = field(default_factory=time.time)
    last_used: float = field(default_factory=time.time)
    records: list[dict] = field(default_factory=list)
    conns: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)  # what the lab did to this sandbox, for the UI
    agent: SyncAgent | None = None
    ip: str = ""

    # ---------------------------------------------------------------- build
    def _base_conf(self, n_port: int, d: Path) -> dict[str, Any]:
        conf: dict[str, Any] = {
            "port": n_port, "bind": self.lab.s.bind, "protected-mode": "no", "requirepass": self.password, "masterauth": self.password,
            "dir": str(d), "dbfilename": "dump.rdb", "save": "", "appendonly": "no", "enable-debug-command": "yes",
            "maxmemory": self.lab.s.maxmemory, "logfile": str(d / "log"), "daemonize": "no", "latency-monitor-threshold": 0,
            "repl-diskless-sync-delay": 0,
        }
        if self.spec.get("modules"):
            conf["loadmodule"] = [str(_modules_dir() / m) for m in MODULES if (_modules_dir() / m).exists()]
        for k, v in (self.spec.get("config") or {}).items():
            conf[k] = v
        return conf

    def _node(self, name: str, role: str, kind: str = "redis") -> Node:
        port = self.lab.node_ports.take(self.lab.s.bind)
        fport = self.lab.ports.take(self.lab.s.bind)
        d = self.root / name
        conf = self._base_conf(port, d) if kind == "redis" else {"port": port, "bind": self.lab.s.bind, "protected-mode": "no", "dir": str(d), "logfile": str(d / "log"), "requirepass": self.password}
        node = Node(name=name, kind=kind, role=role, port=port, front_port=fport, dir=d, conf=conf, password=self.password)
        self.nodes[name] = node
        return node

    async def _front(self, n: Node) -> None:
        n.front = Front(n.name, self.lab.s.bind, n.front_port, n.port, self._record, self._conn)
        await n.front.start()

    def _record(self, rec: dict) -> None:
        self.last_used = time.time()
        if len(self.records) < MAX_RECORDS:
            self.records.append(rec)

    def _conn(self, c: Conn, what: str) -> None:
        if c.internal:
            return
        if what == "seen":
            self.conns.append({"conn": c.id, "node": c.node, "peer": c.peer, "opened": c.opened, "closed": None, "name": c.name, "lib": c.lib})
        else:
            for row in reversed(self.conns):
                if row["conn"] == c.id:
                    row.update(closed=c.closed, name=c.name, lib=c.lib, commands=c.commands, batches=c.batches)
                    break
        if len(self.conns) > 5000:
            del self.conns[:1000]

    async def build(self) -> None:
        self.ip = self.lab.host_ip()
        t = self.topology
        if t == "standalone":
            self._node("redis", "primary")
        elif t in ("replicated", "sentinel"):
            p = self._node("primary", "primary")
            for i in range(int(self.spec.get("replicas", 2 if t == "sentinel" else 1))):
                r = self._node(f"replica-{i + 1}", "replica")
                r.conf.update({"replicaof": f"{self.ip} {p.front_port}", "replica-announce-ip": self.ip, "replica-announce-port": r.front_port})
            p.conf.update({"replica-announce-ip": self.ip, "replica-announce-port": p.front_port})
            if t == "sentinel":
                sp = self.spec.get("sentinel") or {}
                for i in range(3):
                    s = self._node(f"sentinel-{i + 1}", "sentinel", kind="sentinel")
                    s.conf.update({
                        "sentinel announce-ip": self.ip, "sentinel announce-port": s.front_port,
                        "sentinel monitor": f"lab {self.ip} {p.front_port} 2",
                        "sentinel auth-pass": f"lab {self.password}",
                        "sentinel down-after-milliseconds": f"lab {int(sp.get('down_after_ms', 1500))}",
                        "sentinel failover-timeout": f"lab {int(sp.get('failover_timeout_ms', 6000))}",
                        "sentinel parallel-syncs": "lab 1",
                        "sentinel sentinel-pass": self.password,
                    })
        elif t == "cluster":
            for i in range(6):
                n = self._node(f"node-{i + 1}", "primary" if i < 3 else "replica")
                n.bus_port = self.lab.node_ports.take(self.lab.s.bind)
                n.conf.update({
                    "cluster-enabled": "yes", "cluster-config-file": "nodes.conf", "cluster-port": n.bus_port,
                    "cluster-announce-ip": self.ip, "cluster-announce-port": n.front_port, "cluster-announce-bus-port": n.bus_port,
                    "cluster-node-timeout": int((self.spec.get("cluster") or {}).get("node_timeout_ms", 2000)),
                    "cluster-require-full-coverage": (self.spec.get("cluster") or {}).get("require_full_coverage", "yes"),
                    "appendonly": "no",
                })
        elif t == "sites":
            st = self.spec.get("sites") or {}
            a = self._node("site-a", "site")
            b = self._node("site-b", "site")
            if st.get("mode", "replica") == "replica":
                b.role = "replica"
                a.role = "primary"
                b.conf.update({"replicaof": f"{self.ip} {a.front_port}", "replica-announce-ip": self.ip, "replica-announce-port": b.front_port})
        else:
            raise LabError(f"unknown topology {t!r}")
        for n in self.nodes.values():
            await self._front(n)
        order = [n for n in self.nodes.values() if n.kind == "redis" and n.role != "replica"] + [n for n in self.nodes.values() if n.role == "replica"] + [n for n in self.nodes.values() if n.kind == "sentinel"]
        for n in order:
            await n.start()
        if t == "cluster":
            await self._form_cluster()
        if t in ("replicated", "sentinel") or (t == "sites" and (self.spec.get("sites") or {}).get("mode", "replica") == "replica"):
            await self._wait_replicas()
        if t == "sites":
            st = self.spec.get("sites") or {}
            wan = float(st.get("delay_ms", 300))
            if st.get("mode", "replica") == "replica":
                self.nodes["site-a"].front.internal_delay_ms = wan
            else:
                self.agent = SyncAgent(self, wan, st.get("counters", "merge"))
                await self.agent.start()
        if t == "sentinel":
            await self._wait_sentinels()
        await self._seed()
        self.event("ready", f"{t} sandbox ready")
        if t in ("sentinel", "cluster"):
            self._watcher = asyncio.create_task(self._watch_roles())

    async def _watch_roles(self) -> None:
        """Notice promotions (Sentinel or cluster failover) as they happen, for the event log."""
        while True:
            await asyncio.sleep(0.5)
            with contextlib.suppress(Exception):
                await self.refresh_roles()

    async def _form_cluster(self) -> None:
        nodes = list(self.nodes.values())
        prim, reps = nodes[:3], nodes[3:]
        ranges = [(0, 5460), (5461, 10922), (10923, 16383)]
        ids = {}
        for n, (lo, hi) in zip(prim, ranges):
            c = n.client()
            await c.execute_command("CLUSTER", "ADDSLOTSRANGE", lo, hi)
            await c.aclose()
        for n in nodes:
            c = n.client()
            ids[n.name] = await c.execute_command("CLUSTER", "MYID")
            if n is not nodes[0]:
                await c.execute_command("CLUSTER", "MEET", self.ip, nodes[0].front_port, nodes[0].bus_port)
            await c.aclose()
        await self._until(lambda: self._cluster_known(len(nodes)), 20, "cluster nodes to meet")
        for r, p in zip(reps, prim):
            c = r.client()
            for _ in range(50):
                try:
                    await c.execute_command("CLUSTER", "REPLICATE", ids[p.name])
                    break
                except Exception:
                    await asyncio.sleep(0.1)
            await c.aclose()
        await self._until(self._cluster_ok, 30, "the cluster to be ok")
        await self._wait_replicas()

    async def _cluster_known(self, count: int) -> bool:
        for n in self.nodes.values():
            c = n.client()
            try:
                info = await c.execute_command("CLUSTER", "INFO")
                if f"cluster_known_nodes:{count}" not in info:
                    return False
            finally:
                await c.aclose()
        return True

    async def _cluster_ok(self) -> bool:
        for n in self.nodes.values():
            if n.state != "running":
                continue
            c = n.client()
            try:
                info = await c.execute_command("CLUSTER", "INFO")
                if "cluster_state:ok" not in info:
                    return False
                nodes = await c.execute_command("CLUSTER", "NODES")
                text = nodes if isinstance(nodes, str) else str(nodes)
                if re.search(r"\bfail\b", text) or "handshake" in text or text.count("slave") < 3:
                    return False
            finally:
                await c.aclose()
        return True

    async def _until(self, fn, timeout: float, what: str) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if await fn():
                    return
            except Exception:
                pass
            await asyncio.sleep(0.1)
        raise LabError(f"timed out waiting for {what}")

    async def _wait_replicas(self) -> None:
        async def synced() -> bool:
            for n in self.nodes.values():
                if n.role != "replica" or n.state != "running":
                    continue
                c = n.client()
                try:
                    info = await c.info("replication")
                    if info.get("master_link_status") != "up" or info.get("master_sync_in_progress"):
                        return False
                finally:
                    await c.aclose()
            return True

        await self._until(synced, 20, "replicas to sync")

    async def _wait_sentinels(self) -> None:
        async def ready() -> bool:
            for n in self.nodes.values():
                if n.kind != "sentinel":
                    continue
                c = n.client()
                try:
                    m = await c.execute_command("SENTINEL", "MASTER", "lab")
                    d = dict(zip(m[::2], m[1::2])) if isinstance(m, list) else m
                    if int(d.get("num-other-sentinels", 0)) < 2 or int(d.get("num-slaves", 0)) < 1:
                        return False
                finally:
                    await c.aclose()
            return True

        await self._until(ready, 25, "Sentinels to discover each other")

    async def _seed(self) -> None:
        seed = self.spec.get("seed") or []
        if not seed:
            return
        cmds = [c for item in seed for c in expand_seed(item)]
        target = self.primary_for_writes()
        if self.topology == "cluster":
            from redis.asyncio.cluster import RedisCluster

            c = RedisCluster(host=self.ip, port=self.nodes["node-1"].front_port, password=self.password, decode_responses=True)
            # Seeding goes through node-1's tap; drop those records afterwards.
            try:
                for i in range(0, len(cmds), 500):
                    pipe = c.pipeline(transaction=False)
                    for cmd in cmds[i:i + 500]:
                        pipe.execute_command(*cmd)
                    await pipe.execute()
            finally:
                await c.aclose()
        else:
            c = target.client(timeout=30)
            try:
                for i in range(0, len(cmds), 2000):
                    pipe = c.pipeline(transaction=False)
                    for cmd in cmds[i:i + 2000]:
                        pipe.execute_command(*cmd)
                    await pipe.execute()
            finally:
                await c.aclose()
            if self.topology in ("replicated", "sentinel") or (self.topology == "sites" and (self.spec.get("sites") or {}).get("mode", "replica") == "replica"):
                await self._wait_replicas()
        await self._slowlog_reset()
        self.records.clear()
        self.conns.clear()

    async def _slowlog_reset(self) -> None:
        for n in self.nodes.values():
            if n.kind == "redis" and n.state == "running":
                c = n.client()
                try:
                    await c.execute_command("SLOWLOG", "RESET")
                except Exception:
                    pass
                finally:
                    await c.aclose()

    def primary_for_writes(self) -> Node:
        for name in ("redis", "primary", "site-a", "node-1"):
            if name in self.nodes:
                return self.nodes[name]
        return next(iter(self.nodes.values()))

    # ---------------------------------------------------------------- ops
    def event(self, op: str, detail: str) -> None:
        self.events.append({"t": time.time(), "op": op, "detail": detail})
        del self.events[:-200]

    def node(self, name: str) -> Node:
        if name not in self.nodes:
            # Role aliases: "primary" finds whichever node is primary now.
            if name in ("primary", "master"):
                return self.nodes[self.current_primary_name()]
            raise LabError(f"no node {name!r} (nodes: {', '.join(self.nodes)})")
        return self.nodes[name]

    def current_primary_name(self) -> str:
        live = [n for n in self.nodes.values() if n.kind == "redis" and n.role == "primary"]
        for n in sorted(live, key=lambda n: n.state != "running"):  # a killed old primary still says "primary"
            return n.name
        return next(iter(self.nodes))

    async def refresh_roles(self) -> None:
        for n in self.nodes.values():
            if n.kind != "redis" or n.state != "running":
                continue
            c = n.client(timeout=1)
            try:
                info = await c.info("replication")
                role = "primary" if info.get("role") == "master" else "replica"
                if role != n.role and role == "primary" and self.topology in ("sentinel", "cluster"):
                    self.event("promoted", f"{n.name} is now a primary")
                n.role = role
            except Exception:
                pass
            finally:
                await c.aclose()

    async def op(self, op: str, args: dict) -> dict:  # noqa: C901
        self.last_used = time.time()
        name = args.get("node")
        if op == "kill":
            n = self.node(name)
            await n.kill()
        elif op == "start":
            n = self.node(name)
            await n.start()
        elif op == "pause":
            self.node(name).pause()
        elif op == "resume":
            self.node(name).resume()
        elif op == "debug_sleep":
            n = self.node(name)
            c = n.client(timeout=float(args.get("seconds", 1)) + 5)
            asyncio.create_task(self._fire_and_close(c, "DEBUG", "SLEEP", str(args.get("seconds", 1))))
        elif op == "hold":
            self.node(name).front.add_hold(str(args["cmd"]), float(args.get("ms", 1000)), int(args.get("count", 1)), args.get("key"), args.get("client"), int(args.get("skip", 0)))
        elif op == "cut":
            self.node(name).front.set_cut(True)
        elif op == "isolate":
            self.node(name).front.set_isolated(True)
        elif op == "delay":
            f = self.node(name).front
            if args.get("internal"):
                f.internal_delay_ms = float(args.get("ms", 0))
            else:
                f.delay_ms = float(args.get("ms", 0))
        elif op == "heal":
            targets = [self.node(name)] if name else list(self.nodes.values())
            for n in targets:
                if n.front:
                    n.front.set_cut(False)
                    n.front.set_isolated(False)
                    n.front.delay_ms = 0
                    n.front.holds.clear()
        elif op == "failover":
            await self._failover(args)
        elif op == "migrate_begin":
            await self._migrate_begin(int(args["slot"]), args.get("to"))
        elif op == "migrate_keys":
            await self._migrate_keys(int(args["slot"]), int(args.get("count", 1000)))
        elif op == "migrate_end":
            await self._migrate_end(int(args["slot"]))
        elif op == "wan":
            await self._wan(args)
        elif op == "config":
            n = self.node(name) if name else self.primary_for_writes()
            c = n.client()
            try:
                for k, v in (args.get("set") or {}).items():
                    await c.config_set(k, v)
            finally:
                await c.aclose()
        else:
            raise LabError(f"unknown operation {op!r}")
        self.event(op, " ".join(f"{k}={v}" for k, v in args.items()) or op)
        return {"ok": True}

    async def _fire_and_close(self, c, *cmd) -> None:
        try:
            await c.execute_command(*cmd)
        except Exception:
            pass
        finally:
            await c.aclose()

    async def _failover(self, args: dict) -> None:
        if self.topology == "sentinel":
            s = next(n for n in self.nodes.values() if n.kind == "sentinel" and n.state == "running")
            c = s.client()
            try:
                await c.execute_command("SENTINEL", "FAILOVER", "lab")
            finally:
                await c.aclose()
        elif self.topology == "cluster":
            n = self.node(args["node"])  # a replica to promote
            c = n.client()
            try:
                await c.execute_command("CLUSTER", "FAILOVER", *(["FORCE"] if args.get("force") else []))
            finally:
                await c.aclose()
        elif self.topology in ("replicated", "sites"):
            # Manual promotion, the way an operator (or a script) fails over without Sentinel.
            n = self.node(args["node"])
            c = n.client()
            try:
                await c.execute_command("REPLICAOF", "NO", "ONE")
            finally:
                await c.aclose()
            n.role = "primary"
        else:
            raise LabError("this topology has nothing to fail over")

    async def _slot_owner(self, slot: int) -> tuple[Node, str]:
        c = self.nodes["node-1"].client()
        try:
            slots = await c.execute_command("CLUSTER", "SHARDS")
        finally:
            await c.aclose()
        for shard in slots:
            d = dict(zip(shard[::2], shard[1::2])) if isinstance(shard, list) else shard
            rng = d.get("slots") or []
            for i in range(0, len(rng), 2):
                if int(rng[i]) <= slot <= int(rng[i + 1]):
                    for nd in d.get("nodes") or []:
                        nd = dict(zip(nd[::2], nd[1::2])) if isinstance(nd, list) else nd
                        if nd.get("role") == "master":
                            port = int(nd.get("port"))
                            for n in self.nodes.values():
                                if n.front_port == port:
                                    return n, nd.get("id")
        raise LabError(f"no owner for slot {slot}")

    async def _node_id(self, n: Node) -> str:
        c = n.client()
        try:
            return await c.execute_command("CLUSTER", "MYID")
        finally:
            await c.aclose()

    async def _migrate_begin(self, slot: int, to: str | None) -> None:
        src, src_id = await self._slot_owner(slot)
        if to:
            dst = self.node(to)
        else:
            dst = next(n for n in self.nodes.values() if n.role == "primary" and n is not src and n.state == "running")
        dst_id = await self._node_id(dst)
        cd, cs = dst.client(), src.client()
        try:
            await cd.execute_command("CLUSTER", "SETSLOT", slot, "IMPORTING", src_id)
            await cs.execute_command("CLUSTER", "SETSLOT", slot, "MIGRATING", dst_id)
        finally:
            await cd.aclose()
            await cs.aclose()
        self._migration = {"slot": slot, "src": src.name, "dst": dst.name, "src_id": src_id, "dst_id": dst_id}

    async def _migrate_keys(self, slot: int, count: int) -> None:
        m = getattr(self, "_migration", None)
        if not m or m["slot"] != slot:
            raise LabError("no migration in progress for that slot")
        src, dst = self.nodes[m["src"]], self.nodes[m["dst"]]
        c = src.client()
        try:
            keys = await c.execute_command("CLUSTER", "GETKEYSINSLOT", slot, count)
            if keys:
                await c.execute_command("MIGRATE", "127.0.0.1", dst.port, "", 0, 5000, "AUTH", self.password, "KEYS", *keys)
        finally:
            await c.aclose()

    async def _migrate_end(self, slot: int) -> None:
        m = getattr(self, "_migration", None)
        if not m or m["slot"] != slot:
            raise LabError("no migration in progress for that slot")
        while True:
            c = self.nodes[m["src"]].client()
            try:
                left = await c.execute_command("CLUSTER", "COUNTKEYSINSLOT", slot)
            finally:
                await c.aclose()
            if not left:
                break
            await self._migrate_keys(slot, 1000)
        for n in self.nodes.values():
            if n.role == "primary" and n.state == "running":
                c = n.client()
                try:
                    await c.execute_command("CLUSTER", "SETSLOT", slot, "NODE", m["dst_id"])
                finally:
                    await c.aclose()
        self._migration = None

    async def _wan(self, args: dict) -> None:
        if self.topology != "sites":
            raise LabError("only a sites sandbox has a WAN link")
        if self.agent:
            if "delay_ms" in args:
                self.agent.delay_ms = float(args["delay_ms"])
            if "cut" in args:
                self.agent.set_cut(bool(args["cut"]))
        else:
            f = self.nodes["site-a"].front
            if "delay_ms" in args:
                f.internal_delay_ms = float(args["delay_ms"])
            if "cut" in args:
                f.set_isolated(bool(args["cut"]))

    # ---------------------------------------------------------------- views
    async def state(self) -> dict:
        await self.refresh_roles()
        out = {
            "id": self.id, "owner": self.owner, "lesson": self.lesson, "topology": self.topology, "password": self.password,
            "host": self.lab.s.host, "created": self.created, "last_used": self.last_used,
            "nodes": [n.public(self.lab.s.host) for n in self.nodes.values()],
            "admin": [{"name": n.name, "kind": n.kind, "port": n.port, "bus_port": n.bus_port} for n in self.nodes.values()],
            "events": self.events[-50:],
        }
        if self.agent:
            out["sync"] = self.agent.public()
        return out

    async def destroy(self) -> None:
        if getattr(self, "_watcher", None):
            self._watcher.cancel()
        if self.agent:
            await self.agent.stop()
        for n in self.nodes.values():
            if n.front:
                await n.front.close()
            if n.state in ("running", "paused"):
                await n.kill()
            self.lab.ports.give(n.front_port)
            self.lab.node_ports.give(n.port, *( [n.bus_port] if n.bus_port else []))
        shutil.rmtree(self.root, ignore_errors=True)


class Lab:
    def __init__(self, settings: LabSettings | None = None):
        self.s = settings or LabSettings()
        self.ports = Ports(*self.s.ports)
        self.node_ports = Ports(*self.s.node_ports)
        self.sandboxes: dict[str, Sandbox] = {}
        self.lock = asyncio.Lock()
        self._ip: str | None = None

    def host_ip(self) -> str:
        if self._ip is None:
            try:
                self._ip = socket.gethostbyname(self.s.host)
            except OSError:
                self._ip = self.s.host
        return self._ip

    @staticmethod
    def spec_key(spec: dict) -> str:
        return hashlib.sha256(json.dumps(spec, sort_keys=True, default=str).encode()).hexdigest()[:12]

    async def create(self, owner: str, lesson: str, spec: dict) -> Sandbox:
        topology = spec.get("topology", "standalone")
        if topology not in TOPOLOGIES:
            raise LabError(f"unknown topology {topology!r}")
        async with self.lock:
            # One owner keeps at most `per_owner` sandboxes: the oldest go first.
            mine = sorted((s for s in self.sandboxes.values() if s.owner == owner), key=lambda s: s.last_used)
            while len(mine) >= self.s.per_owner:
                old = mine.pop(0)
                await self._destroy(old.id)
            if len(self.sandboxes) >= self.s.max_sandboxes:
                oldest = min(self.sandboxes.values(), key=lambda s: s.last_used)
                if time.time() - oldest.last_used < 120:
                    raise LabError("the lab is full; try again in a minute")
                await self._destroy(oldest.id)
            sid = secrets.token_hex(5)
            root = self.s.data_dir / sid
            sb = Sandbox(id=sid, owner=owner, lesson=lesson, topology=topology, spec=spec, password=secrets.token_urlsafe(18), root=root, lab=self)
            self.sandboxes[sid] = sb
        try:
            await sb.build()
        except Exception:
            await self._destroy(sid)
            raise
        return sb

    async def _destroy(self, sid: str) -> None:
        sb = self.sandboxes.pop(sid, None)
        if sb:
            await sb.destroy()

    async def destroy(self, sid: str) -> None:
        async with self.lock:
            await self._destroy(sid)

    def get(self, sid: str) -> Sandbox:
        sb = self.sandboxes.get(sid)
        if not sb:
            raise LabError(f"no sandbox {sid}")
        return sb

    async def reap(self) -> None:
        while True:
            await asyncio.sleep(30)
            now = time.time()
            for sid, sb in list(self.sandboxes.items()):
                if now - sb.last_used > self.s.idle_s:
                    log.info("reaping idle sandbox %s (%s)", sid, sb.lesson)
                    await self.destroy(sid)

    async def close(self) -> None:
        for sid in list(self.sandboxes):
            await self.destroy(sid)


def create_lab_app():
    """``python -m benchtop redislab``: the lab's HTTP API (fixed operations only)."""
    from fastapi import FastAPI, HTTPException
    from pydantic import BaseModel

    lab = Lab()
    app = FastAPI(title="redislab")

    class CreateRequest(BaseModel):
        owner: str
        lesson: str = ""
        spec: dict = {}

    class OpRequest(BaseModel):
        op: str
        args: dict = {}

    @app.on_event("startup")
    async def _start() -> None:
        shutil.rmtree(lab.s.data_dir, ignore_errors=True)
        lab.s.data_dir.mkdir(parents=True, exist_ok=True)
        app.state.reaper = asyncio.create_task(lab.reap())

    @app.on_event("shutdown")
    async def _stop() -> None:
        await lab.close()

    def fail(e: Exception) -> HTTPException:
        return HTTPException(400 if isinstance(e, LabError) else 500, str(e))

    @app.get("/healthz")
    async def healthz() -> dict:
        exe = _bin_dir() / "redis-server"
        return {"ok": exe.exists(), "sandboxes": len(lab.sandboxes), "max": lab.s.max_sandboxes, "host": lab.s.host}

    @app.post("/sandboxes")
    async def create(req: CreateRequest) -> dict:
        try:
            sb = await lab.create(req.owner, req.lesson, req.spec)
            return await sb.state()
        except Exception as e:
            log.exception("create failed")
            raise fail(e)

    @app.get("/sandboxes/{sid}")
    async def get(sid: str) -> dict:
        try:
            return await lab.get(sid).state()
        except LabError as e:
            raise HTTPException(404, str(e))

    @app.post("/sandboxes/{sid}/op")
    async def op(sid: str, req: OpRequest) -> dict:
        try:
            sb = lab.get(sid)
            await sb.op(req.op, req.args)
            return await sb.state()
        except LabError as e:
            raise HTTPException(400, str(e))
        except Exception as e:
            log.exception("op %s failed", req.op)
            raise fail(e)

    @app.post("/sandboxes/{sid}/touch")
    async def touch(sid: str) -> dict:
        try:
            lab.get(sid).last_used = time.time()
        except LabError as e:
            raise HTTPException(404, str(e))
        return {"ok": True}

    @app.get("/sandboxes/{sid}/records")
    async def records(sid: str, since: int = 0) -> dict:
        try:
            sb = lab.get(sid)
        except LabError as e:
            raise HTTPException(404, str(e))
        return {"records": sb.records[since:since + 5000], "next": min(len(sb.records), since + 5000), "conns": sb.conns[-2000:], "events": sb.events[-100:],
                "sync": sb.agent.public() if sb.agent else None}

    @app.delete("/sandboxes/{sid}")
    async def delete(sid: str) -> dict:
        await lab.destroy(sid)
        return {"ok": True}

    return app
