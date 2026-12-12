"""Workspaces for task lessons: where the learner operates the broker by hand.

A task lesson names its workspace in front matter:

    workspace:
      type: vhost            # a vhost of their own on the shared cluster: ws-<user>-<lesson>
      setup: {...}           # topology and messages to start from (same shape as broker.setup)
    workspace:
      type: sandbox          # a throwaway cluster they may break: join, reset, upgrade, configure
      sandbox: {nodes: 3, image: rabbitmq:3.12-management, config: "..."}
    workspace:
      type: cluster          # the shared cluster itself (read-only commands, lab node verbs)

The console runs rabbitmqctl and friends on a node through the controller, and
records every command, so a check can ask "did they look before they acted?".
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from datetime import datetime
from dataclasses import dataclass, field
from typing import Any

from .broker import Broker, bulk_publish
from .controller import ControllerClient, parse_console
from urllib.parse import quote

from .runs import apply_topology, expand_messages

log = logging.getLogger("benchtop.rabbitmq.workspaces")

# Commands that change the shared cluster for everyone. Allowed in a sandbox, or when a lesson lists them.
CLUSTER_WIDE = {
    "reset", "force_reset", "forget_cluster_node", "join_cluster", "change_cluster_node_type", "rename_cluster_node",
    "update_cluster_nodes", "stop", "shutdown", "stop_app", "start_app", "delete_user", "change_password", "clear_password",
    "add_user", "set_user_tags", "set_vm_memory_high_watermark", "set_disk_free_limit", "eval", "close_all_connections",
    "close_connection", "set_cluster_name", "enable_feature_flag", "set_log_level", "add_vhost", "delete_vhost",
    "set_global_parameter", "clear_global_parameter", "import_definitions", "force_boot", "drain", "revive",
    "grow", "shrink", "rebalance", "delete_member", "add_member", "enable", "disable", "set",
}
# Commands that act on a vhost: on the shared cluster they must name the learner's own.
VHOST_SCOPED = {
    "set_policy", "clear_policy", "set_operator_policy", "clear_operator_policy", "purge_queue", "delete_queue",
    "set_parameter", "clear_parameter", "set_permissions", "clear_permissions", "set_vhost_limits", "clear_vhost_limits",
    "list_queues", "list_exchanges", "list_bindings", "list_consumers", "list_policies", "list_operator_policies",
    "list_parameters", "list_permissions", "list_channels", "list_connections", "set_queue_limits",
    "declare", "delete", "publish", "get", "purge", "list", "sync_queue", "cancel_sync_queue",
}


@dataclass
class Workspace:
    key: str
    user_id: str
    lesson: str
    type: str
    vhost: str = ""
    user: str = ""
    password: str = ""
    sandbox: str | None = None
    sandbox_state: dict | None = None
    history: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    created: float = field(default_factory=time.time)
    used: float = field(default_factory=time.time)
    ready: bool = False
    error: str | None = None
    extra_users: list[str] = field(default_factory=list)

    def public(self) -> dict:
        return {
            "type": self.type, "vhost": self.vhost, "user": self.user, "password": self.password, "sandbox": self.sandbox_state,
            "history": self.history[-200:], "events": self.events[-200:], "ready": self.ready, "error": self.error,
        }


def _short(s: str) -> str:
    return hashlib.sha1(s.encode()).hexdigest()[:8]


class Workspaces:
    def __init__(self, broker: Broker, controller: ControllerClient | None, settings):
        self.broker, self.controller, self.settings = broker, controller, settings
        self.items: dict[str, Workspace] = {}
        self.by_vhost: dict[str, Workspace] = {}
        self.locks: dict[str, asyncio.Lock] = {}

    def key(self, user_id: str, lesson_id: str) -> str:
        return f"{user_id}:{lesson_id}"

    def get(self, user_id: str, lesson_id: str) -> Workspace | None:
        return self.items.get(self.key(user_id, lesson_id))

    def on_event(self, vhost: str, ev: dict) -> None:
        ws = self.by_vhost.get(vhost)
        if ws is not None and len(ws.events) < 2000:
            ws.events.append(ev)

    async def ensure(self, user_id: str, lesson, reset: bool = False) -> Workspace:
        key = self.key(user_id, lesson.id)
        lock = self.locks.setdefault(key, asyncio.Lock())
        async with lock:
            ws = self.items.get(key)
            if ws and ws.ready and not reset:
                ws.used = time.time()
                return ws
            if ws:
                for u in ws.extra_users:
                    await self.broker.delete(f"/users/{quote(u, safe='')}")
            spec = lesson.meta.get("workspace") or {"type": "vhost"}
            ws = Workspace(key=key, user_id=user_id, lesson=lesson.id, type=spec.get("type", "vhost"))
            self.items[key] = ws
            tag = _short(key)
            try:
                if ws.type in ("vhost", "cluster"):
                    ws.vhost = f"ws-{tag}"
                    ws.user = ws.vhost
                    await self.broker.delete_vhost(ws.vhost, ws.user)
                    ws.password = await self.broker.create_vhost(ws.vhost, ws.user, tags="management")
                    self.by_vhost[ws.vhost] = ws
                    setup = spec.get("setup") or {}
                    # Extra users the task needs (users are cluster-wide, so they're named after the vhost).
                    for u in setup.get("users", []):
                        name = u["name"].replace("$VHOST", ws.vhost)
                        await self.broker.put(f"/users/{quote(name, safe='')}", {"password": u.get("password", "app"), "tags": u.get("tags", "")})
                        ws.extra_users.append(name)
                        if u.get("permissions"):
                            p = u["permissions"]
                            await self.broker.put(f"/permissions/{quote(ws.vhost, safe='')}/{quote(name, safe='')}", {"configure": p.get("configure", ""), "write": p.get("write", ""), "read": p.get("read", "")})
                    await apply_topology(self.broker, ws.vhost, setup)
                    msgs = [m for p in setup.get("publish", []) for m in expand_messages(p)]
                    if msgs:
                        await asyncio.to_thread(bulk_publish, self.settings.amqp_host, self.settings.amqp_port, ws.vhost, ws.user, ws.password, msgs)
                    # Topology that must come after the messages (e.g. a policy that adds mirrors to full queues).
                    if setup.get("after_publish"):
                        await apply_topology(self.broker, ws.vhost, setup["after_publish"])
                elif ws.type == "sandbox":
                    if not self.controller:
                        raise RuntimeError("Sandboxes need the controller service.")
                    ws.sandbox = f"{tag}"
                    ws.sandbox_state = await self.controller.sandbox("POST", ws.sandbox, spec.get("sandbox") or {})
                    await self.wait_sandbox(ws, spec)
                ws.ready = True
            except Exception as e:
                log.exception("workspace %s failed", key)
                ws.error = str(e)
            return ws

    async def wait_sandbox(self, ws: Workspace, spec: dict) -> None:
        """Wait until every sandbox node answers (a fresh node takes ~10 s to boot)."""
        deadline = time.monotonic() + 120
        for n in ws.sandbox_state["nodes"]:
            while time.monotonic() < deadline:
                r = await self.controller.exec(n["node"], ["rabbitmq-diagnostics", "-q", "check_running"], sandbox=ws.sandbox, timeout=10)
                if r["code"] == 0:
                    break
                await asyncio.sleep(2)
        for cmd in (spec.get("sandbox") or {}).get("after_boot", []):
            node, line = cmd.split(" ", 1) if cmd.split(" ", 1)[0].startswith("sbx") else ("sbx1", cmd)
            await self.run_line(ws, line, node, record=False)

    async def run_line(self, ws: Workspace, line: str, node: str, lesson=None, record: bool = True) -> dict:
        ws.used = time.time()
        line = line.strip()
        started = time.time()
        try:
            kind, argv = parse_console(line)
        except ValueError as e:
            entry = {"line": line, "node": node, "code": 2, "output": str(e), "t": started}
            ws.history.append(entry) if record else None
            return entry
        argv = [a.replace("$VHOST", ws.vhost or "/") for a in argv]
        if kind == "empty":
            return {"line": line, "node": node, "code": 0, "output": "", "t": started}
        if not self.controller:
            entry = {"line": line, "node": node, "code": 2, "output": "The console needs the controller service, which isn't running.", "t": started}
        elif kind == "lab":
            entry = await self._lab_verb(ws, argv, node, lesson)
            entry |= {"line": line, "t": started}
        elif kind == "perf":
            entry = await self._perf_test(ws, argv, node)
            entry |= {"line": line, "t": started}
        else:
            if node.startswith("@"):
                node = node[1:]
            problem = self._forbidden(ws, argv, lesson)
            if problem:
                entry = {"line": line, "node": node, "code": 2, "output": problem, "t": started}
            else:
                r = await self.controller.exec(node, argv, sandbox=ws.sandbox, timeout=float((lesson.meta.get("console") or {}).get("timeout", 45)) if lesson else 45)
                entry = {"line": line, "node": node, "code": r["code"], "output": r["output"], "t": started, "duration_ms": r.get("duration_ms")}
        if record:
            ws.history.append(entry)
        return entry

    async def _perf_test(self, ws: Workspace, argv: list[str], node: str) -> dict:
        """PerfTest against the learner's own vhost, as its own user. `-z` caps the run (max 60 s)."""
        if ws.type != "vhost":
            return {"node": node, "code": 2, "output": "perf-test runs against the shared cluster's vhost workspaces only."}
        if any(a in ("--uri", "-h", "--uris", "-H") for a in argv):
            return {"node": node, "code": 2, "output": "Leave out --uri: the lab points PerfTest at your vhost, as your user."}
        seconds = 20
        rest: list[str] = []
        it = iter(argv)
        for a in it:
            if a in ("-z", "--time"):
                try:
                    seconds = max(5, min(int(next(it)), 60))
                except (StopIteration, ValueError):
                    return {"node": node, "code": 2, "output": "-z takes a number of seconds."}
            else:
                rest.append(a)
        host = (node or "rmq1").lstrip("@")
        uri = f"amqp://{quote(ws.user, safe='')}:{quote(ws.password, safe='')}@{host}:5672/{quote(ws.vhost, safe='')}"
        try:
            r = await self.controller.perf_test(["--uri", uri, *rest], seconds)
        except Exception as e:
            return {"node": node, "code": 1, "output": f"PerfTest failed to start: {e}"}
        out = r.get("output", "")
        return {"node": host, "code": 0 if "test stopped" in out or "sending rate avg" in out else 1, "output": out, "duration_ms": r.get("duration_ms")}

    def _forbidden(self, ws: Workspace, argv: list[str], lesson) -> str | None:
        if ws.type == "sandbox":
            return None
        allow = set(((lesson.meta.get("console") or {}).get("allow") or []) if lesson else [])
        sub = next((a for a in argv[1:] if not a.startswith("-") and a not in ("-n", "-p", "--vhost", "-q")), "")
        # skip option values: the first word that isn't an option or an option's value
        words, skip = [], False
        for a in argv[1:]:
            if skip:
                skip = False
                continue
            if a in ("-n", "--node", "-p", "--vhost", "-t", "--timeout", "-V", "-u", "--username", "-P", "--password", "-H", "--host", "-P", "--port", "-f", "--format"):
                skip = True
                continue
            if a.startswith("-"):
                continue
            words.append(a)
        sub = words[0] if words else sub
        if sub in CLUSTER_WIDE and sub not in allow:
            return f"`{sub}` changes the shared cluster for everyone, so it's off here. Lessons that need it give you a sandbox cluster of your own."
        if argv[0] == "rabbitmqadmin":
            vh = _opt(argv, ("-V", "--vhost"))
            if sub in VHOST_SCOPED and vh not in (ws.vhost,) and sub not in allow:
                return f"On the shared cluster, point rabbitmqadmin at your vhost: add `-V $VHOST` (it's `{ws.vhost}`)."
            if not _opt(argv, ("-u", "--username")):
                pass
            return None
        if sub in VHOST_SCOPED and sub not in allow:
            vh = _opt(argv, ("-p", "--vhost"))
            if vh != ws.vhost:
                return f"`{sub}` acts on one vhost and defaults to `/`. Yours is `{ws.vhost}`: add `-p $VHOST`."
        return None

    async def _lab_verb(self, ws: Workspace, argv: list[str], node: str, lesson) -> dict:
        allowed = set(((lesson.meta.get("console") or {}).get("lab") or []) if lesson else [])
        if len(argv) < 2:
            return {"node": node, "code": 2, "output": "Usage: lab stop|start|kill|restart|disconnect|connect|pause|unpause <node>, or lab upgrade <node> <image> in a sandbox"}
        op, target = argv[0], argv[1]
        if op == "upgrade":
            if ws.type != "sandbox":
                return {"node": target, "code": 2, "output": "`lab upgrade` works on sandbox nodes only."}
            if len(argv) < 3:
                return {"node": target, "code": 2, "output": "Usage: lab upgrade <node> <image>, e.g. lab upgrade sbx3 rabbitmq:3.13-management"}
            try:
                r = await self.controller.sandbox("POST", f"{ws.sandbox}/node", {"op": "upgrade", "node": target, "image": argv[2]})
                return {"node": target, "code": 0, "output": f"{target}: stopped, replaced with {argv[2]} (same data directory and config), started. Wait for it to boot, then check it rejoined."}
            except Exception as e:
                return {"node": target, "code": 1, "output": f"upgrade {target} failed: {e}"}
        if ws.type != "sandbox" and op not in allowed:
            return {"node": target, "code": 2, "output": f"`lab {op}` isn't part of this lesson." + (f" You can use: {', '.join('lab ' + a for a in sorted(allowed))}." if allowed else "")}
        try:
            if ws.type == "sandbox":
                r = await self.controller.sandbox("POST", f"{ws.sandbox}/node", {"op": op, "node": target})
            else:
                r = await self.controller.node_action(op, target)
            return {"node": target, "code": 0, "output": f"{target}: {op} done (container {r.get('container')})."}
        except Exception as e:
            return {"node": target, "code": 1, "output": f"{op} {target} failed: {e}"}

    async def snapshot(self, ws: Workspace, lesson) -> dict:
        """What checks read for a task: the workspace vhost, its messages (peeked), nodes."""
        ws.used = time.time()
        out: dict[str, Any] = {"vhost": ws.vhost, "events": ws.events, "console": ws.history}
        if ws.vhost:
            snap = await self.broker.snapshot(ws.vhost)
            out["snapshot"] = snap
            out["messages"] = {}
            wanted = {c["queue"] for c in lesson.checks() if c.get("type") in ("messages", "sequence") and c.get("queue")}
            for qn in wanted:
                out["messages"][qn] = await self.peek(ws.vhost, qn)
        if ws.type == "sandbox":
            out["nodes"] = await self.sandbox_nodes(ws)
        else:
            out["nodes"] = await self.broker.nodes()
        access = [c for c in lesson.checks() if c.get("type") == "access"]
        if access:
            out["access"] = {c["id"]: await asyncio.to_thread(try_access, self.settings.amqp_host, self.settings.amqp_port, ws.vhost, c) for c in access}
        return out

    async def peek(self, vhost: str, queue: str, limit: int = 500) -> list[dict]:
        """Read messages without consuming them (they go back to the queue, marked redelivered)."""
        from urllib.parse import quote
        r = await self.broker.post(f"/queues/{quote(vhost, safe='')}/{quote(queue, safe='')}/get", {"count": limit, "ackmode": "ack_requeue_true", "encoding": "auto", "truncate": 50000})
        if r.status_code != 200:
            return []
        msgs = []
        for m in r.json():
            headers = (m.get("properties") or {}).get("headers") or {}
            deaths = headers.get("x-death") or []
            body = m.get("payload", "")
            try:
                j = json.loads(body)
            except (ValueError, TypeError):
                j = None
            msgs.append({"body": body, "json": j, "routing_key": m.get("routing_key"), "exchange": m.get("exchange"), "properties": {k: v for k, v in (m.get("properties") or {}).items() if k != "headers"},
                         "headers": headers, "death_reason": deaths[0].get("reason") if deaths else None, "death_count": deaths[0].get("count") if deaths else 0})
        return msgs

    async def sandbox_nodes(self, ws: Workspace) -> list[dict]:
        """Each sandbox node's own view of the cluster, from `rabbitmqctl cluster_status`."""
        state = await self.controller.sandbox("GET", ws.sandbox)
        ws.sandbox_state = state
        out = []
        for n in state["nodes"]:
            entry: dict[str, Any] = {"name": f"rabbit@{n['node']}", "container": n["container"], "image": n.get("image"), "running": False}
            if n["container"] == "running":
                r = await self.controller.exec(n["node"], ["rabbitmqctl", "cluster_status", "--formatter", "json"], sandbox=ws.sandbox, timeout=15)
                if r["code"] == 0:
                    try:
                        cs = json.loads(r["output"][r["output"].index("{"):])
                        entry |= {
                            "running": f"rabbit@{n['node']}" in cs.get("running_nodes", []),
                            "members": sorted(cs.get("disk_nodes", []) + cs.get("ram_nodes", [])),
                            "running_nodes": sorted(cs.get("running_nodes", [])),
                            "partitions": cs.get("partitions", {}),
                            "alarms": cs.get("alarms", []),
                            "versions": {k: v.get("rabbitmq_version") for k, v in (cs.get("versions") or {}).items()},
                            "cluster_name": cs.get("cluster_name"),
                            "maintenance": cs.get("maintenance_status", {}),
                        }
                        entry["member_count"] = len(entry["members"])
                    except (ValueError, KeyError):
                        entry["status_error"] = r["output"][-300:]
                else:
                    entry["status_error"] = r["output"][-300:]
                ff = await self.controller.exec(n["node"], ["rabbitmqctl", "list_feature_flags", "--formatter", "json", "name", "state"], sandbox=ws.sandbox, timeout=15)
                if ff["code"] == 0:
                    try:
                        flags = json.loads(ff["output"][ff["output"].index("["):])
                        entry["feature_flags_disabled"] = sorted(f["name"] for f in flags if f.get("state") != "enabled")
                        entry["feature_flags_all_enabled"] = not entry["feature_flags_disabled"]
                    except (ValueError, KeyError):
                        pass
                v = await self.controller.exec(n["node"], ["rabbitmqctl", "version"], sandbox=ws.sandbox, timeout=10)
                if v["code"] == 0:
                    entry["version"] = v["output"].strip().splitlines()[-1]
            out.append(entry)
        return out

    async def reap(self, sandbox_idle_s: float = 1200, orphan_age_s: float = 600) -> int:
        """Delete sandbox clusters nobody has touched for a while, and ones no workspace
        owns any more (left behind when the lab restarted). Each is three nodes' worth of memory."""
        now = time.time()
        gone = 0
        for ws in list(self.items.values()):
            if ws.sandbox and now - ws.used > sandbox_idle_s:
                log.info("reaping idle sandbox %s (%s)", ws.sandbox, ws.lesson)
                await self.delete(ws)
                gone += 1
        if self.controller:
            owned = {ws.sandbox for ws in self.items.values() if ws.sandbox}
            try:
                listed = await self.controller.sandboxes()
            except Exception:
                return gone
            for sb in listed:
                try:
                    age = now - datetime.fromisoformat(sb["created"][:26].rstrip("Z") + "+00:00").timestamp()
                except ValueError:
                    continue
                if sb["sid"] not in owned and age > orphan_age_s:
                    log.info("reaping orphaned sandbox %s", sb["sid"])
                    await self.controller.sandbox("DELETE", sb["sid"])
                    gone += 1
        return gone

    async def delete(self, ws: Workspace) -> None:
        for u in ws.extra_users:
            await self.broker.delete(f"/users/{quote(u, safe='')}")
        if ws.vhost:
            await self.broker.delete_vhost(ws.vhost, ws.user)
            self.by_vhost.pop(ws.vhost, None)
        if ws.sandbox and self.controller:
            try:
                await self.controller.sandbox("DELETE", ws.sandbox)
            except Exception:
                pass
        self.items.pop(ws.key, None)


def _opt(argv: list[str], names: tuple[str, ...]) -> str | None:
    for i, a in enumerate(argv):
        if a in names and i + 1 < len(argv):
            return argv[i + 1]
        for n in names:
            if a.startswith(n + "="):
                return a.split("=", 1)[1]
    return None


def try_access(host: str, port: int, vhost: str, check: dict) -> list[dict]:
    """Act as a user and record what the broker allowed: the only honest test of permissions."""
    import pika

    results = []
    for action in check.get("actions", []):
        kind = next(k for k in ("publish", "declare_queue", "consume", "declare_exchange", "bind", "connect") if k in action)
        target = action[kind]
        outcome, detail = "ok", ""
        try:
            user = str(check.get("user", "app")).replace("$VHOST", vhost)
            params = pika.ConnectionParameters(host, port, vhost, pika.PlainCredentials(user, check.get("password", "app")), connection_attempts=1, socket_timeout=5)
            conn = pika.BlockingConnection(params)
            try:
                ch = conn.channel()
                if kind == "publish":
                    ch.confirm_delivery()
                    ch.basic_publish(target, action.get("routing_key", ""), b"access check")
                elif kind == "declare_queue":
                    ch.queue_declare(target, durable=True)
                elif kind == "declare_exchange":
                    ch.exchange_declare(target, "direct", durable=True)
                elif kind == "consume":
                    ch.basic_get(target)
                elif kind == "bind":
                    ch.queue_bind(target, action.get("exchange", ""), action.get("routing_key", ""))
            finally:
                if conn.is_open:
                    conn.close()
        except pika.exceptions.ProbableAccessDeniedError as e:
            outcome, detail = "denied", "could not open the vhost: " + str(e)[:200]
        except pika.exceptions.ProbableAuthenticationError:
            outcome, detail = "denied", "login refused (wrong user or password)"
        except pika.exceptions.ChannelClosedByBroker as e:
            outcome = "denied" if e.reply_code == 403 else "error"
            detail = f"{e.reply_code} {e.reply_text}"
        except Exception as e:
            outcome, detail = "error", f"{type(e).__name__}: {e}"[:200]
        results.append({"action": kind, "target": target, "expect": action.get("expect", "ok"), "outcome": outcome, "detail": detail})
    return results
