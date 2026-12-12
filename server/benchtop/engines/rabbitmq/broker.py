"""The lab's view of RabbitMQ: the management HTTP API, plus a little AMQP.

Everything a check reads comes through here, scoped to one vhost, so a run only
ever sees its own exchanges, queues, bindings, messages and counters.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import secrets
import time
from typing import Any
from urllib.parse import quote

import httpx

log = logging.getLogger("benchtop.rabbitmq.broker")


def q(s: str) -> str:
    return quote(s, safe="")


class Broker:
    def __init__(self, url: str, user: str, password: str, amqp_host: str = "localhost", amqp_port: int = 5672):
        self.url = url.rstrip("/")
        self.auth = (user, password)
        self.amqp_host, self.amqp_port = amqp_host, amqp_port
        self.http = httpx.AsyncClient(base_url=self.url + "/api", auth=self.auth, timeout=10.0)

    async def close(self) -> None:
        await self.http.aclose()

    # ------------------------------------------------------------ raw
    async def get(self, path: str, **params) -> Any:
        r = await self.http.get(path, params=params or None)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    async def put(self, path: str, body: dict | None = None) -> httpx.Response:
        return await self.http.put(path, json=body or {})

    async def delete(self, path: str) -> httpx.Response:
        return await self.http.delete(path)

    async def post(self, path: str, body: dict) -> httpx.Response:
        return await self.http.post(path, json=body)

    async def healthy(self) -> bool:
        try:
            r = await self.http.get("/overview", timeout=2.0)
            return r.status_code == 200
        except httpx.HTTPError:
            return False

    # ------------------------------------------------------------ vhosts and users
    async def create_vhost(self, vhost: str, user: str | None = None, password: str | None = None, tags: str = "", tracing: bool = False) -> str:
        """Create a vhost and a user that can only reach it. Returns the password."""
        password = password or secrets.token_urlsafe(12)
        await self.put(f"/vhosts/{q(vhost)}", {"tracing": tracing})
        if user:
            await self.put(f"/users/{q(user)}", {"password": password, "tags": tags})
            await self.put(f"/permissions/{q(vhost)}/{q(user)}", {"configure": ".*", "write": ".*", "read": ".*"})
        # The lab's own user needs access too, for draining and setup.
        await self.put(f"/permissions/{q(vhost)}/{q(self.auth[0])}", {"configure": ".*", "write": ".*", "read": ".*"})
        return password

    async def delete_vhost(self, vhost: str, user: str | None = None) -> None:
        try:
            await self.delete(f"/vhosts/{q(vhost)}")
            if user:
                await self.delete(f"/users/{q(user)}")
        except httpx.HTTPError as e:
            log.warning("could not delete %s: %s", vhost, e)

    async def close_connections(self, vhost: str, reason: str = "closed by the lab") -> int:
        # Leave the lab's own connections (the firehose tracer) alone: closing the
        # tracer would stop the exact counts that checks read for the rest of the run.
        conns = [c for c in await self.get(f"/vhosts/{q(vhost)}/connections") or [] if c.get("user") != self.auth[0]]
        for c in conns:
            await self.http.delete(f"/connections/{q(c['name'])}", headers={"X-Reason": reason})
        return len(conns)

    # ------------------------------------------------------------ topology
    async def declare_exchange(self, vhost: str, name: str, type_: str = "direct", durable: bool = True, arguments: dict | None = None) -> None:
        r = await self.put(f"/exchanges/{q(vhost)}/{q(name)}", {"type": type_, "durable": durable, "arguments": arguments or {}})
        r.raise_for_status()

    async def declare_queue(self, vhost: str, name: str, durable: bool = True, arguments: dict | None = None, node: str | None = None, auto_delete: bool = False) -> None:
        body: dict[str, Any] = {"durable": durable, "auto_delete": auto_delete, "arguments": arguments or {}}
        if node:
            body["node"] = node if "@" in node else f"rabbit@{node}"
        r = await self.put(f"/queues/{q(vhost)}/{q(name)}", body)
        r.raise_for_status()

    async def bind(self, vhost: str, source: str, destination: str, routing_key: str = "", arguments: dict | None = None, destination_type: str = "q") -> None:
        r = await self.post(f"/bindings/{q(vhost)}/e/{q(source)}/{destination_type}/{q(destination)}", {"routing_key": routing_key, "arguments": arguments or {}})
        r.raise_for_status()

    async def set_policy(self, vhost: str, name: str, pattern: str, definition: dict, priority: int = 0, apply_to: str = "queues") -> None:
        r = await self.put(f"/policies/{q(vhost)}/{q(name)}", {"pattern": pattern, "definition": definition, "priority": priority, "apply-to": apply_to})
        r.raise_for_status()

    async def delete_policy(self, vhost: str, name: str) -> None:
        await self.delete(f"/policies/{q(vhost)}/{q(name)}")

    async def publish(self, vhost: str, exchange: str, routing_key: str, body: str, properties: dict | None = None) -> bool:
        r = await self.post(f"/exchanges/{q(vhost)}/{q(exchange or 'amq.default')}/publish",
                            {"properties": properties or {}, "routing_key": routing_key, "payload": body, "payload_encoding": "string"})
        r.raise_for_status()
        return bool(r.json().get("routed"))

    # ------------------------------------------------------------ state
    async def snapshot(self, vhost: str) -> dict:
        """Everything a check might read about one vhost."""
        v = q(vhost)
        queues, exchanges, bindings, policies, consumers, info, conns, chans = await asyncio.gather(
            self.get(f"/queues/{v}"), self.get(f"/exchanges/{v}"), self.get(f"/bindings/{v}"), self.get(f"/policies/{v}"),
            self.get(f"/consumers/{v}"), self.get(f"/vhosts/{v}"), self.get(f"/vhosts/{v}/connections"), self.get(f"/vhosts/{v}/channels"),
            return_exceptions=True,
        )
        def ok(x: Any) -> Any:
            return [] if isinstance(x, BaseException) or x is None else x
        stats = (ok(info) or {}).get("message_stats", {}) if not isinstance(info, BaseException) and info else {}
        return {
            "vhost": vhost,
            "queues": [_queue(x) for x in ok(queues) if not x["name"].startswith("lab.")],
            "exchanges": [_exchange(x) for x in ok(exchanges) if x.get("name") and not x["name"].startswith("amq.")],
            "bindings": [_binding(x) for x in ok(bindings) if x.get("source") and not x["destination"].startswith("lab.")],
            "policies": [{"name": p["name"], "pattern": p["pattern"], "apply_to": p.get("apply-to"), "definition": p.get("definition", {}), "priority": p.get("priority", 0)} for p in ok(policies)],
            "consumers": [{"queue": c["queue"]["name"], "tag": c.get("consumer_tag"), "prefetch": c.get("prefetch_count"), "ack_required": c.get("ack_required"), "channel": (c.get("channel_details") or {}).get("name")} for c in ok(consumers) if not c["queue"]["name"].startswith("lab.")],
            "connections": [{"name": c["name"], "node": c.get("node"), "channels": c.get("channels", 0), "state": c.get("state"), "client": (c.get("client_properties") or {}).get("connection_name")} for c in ok(conns) if c.get("user") != self.auth[0]],
            "channels": [{"name": c["name"], "prefetch": c.get("prefetch_count"), "unacked": c.get("messages_unacknowledged", 0), "unconfirmed": c.get("messages_unconfirmed", 0), "confirm": c.get("confirm"), "state": c.get("state")} for c in ok(chans) if c.get("user") != self.auth[0]],
            "stats": {k: stats.get(k, 0) for k in ("publish", "confirm", "deliver", "deliver_no_ack", "deliver_get", "get", "get_no_ack", "redeliver", "ack", "drop_unroutable", "return_unroutable")},
            "time": time.time(),
        }

    async def drain(self, vhost: str, queue: str, limit: int = 2000) -> list[dict]:
        """Take every message out of a queue, recording what a check might read."""
        out: list[dict] = []
        while len(out) < limit:
            r = await self.post(f"/queues/{q(vhost)}/{q(queue)}/get", {"count": min(500, limit - len(out)), "ackmode": "ack_requeue_false", "encoding": "auto", "truncate": 50000})
            if r.status_code != 200:
                break
            batch = r.json()
            if not batch:
                break
            for m in batch:
                props = m.get("properties") or {}
                body = m.get("payload", "")
                if m.get("payload_encoding") == "base64":
                    try:
                        body = base64.b64decode(body).decode("utf-8", "replace")
                    except Exception:
                        pass
                headers = props.get("headers") or {}
                deaths = headers.get("x-death") or []
                out.append({
                    "body": body, "routing_key": m.get("routing_key"), "exchange": m.get("exchange"), "redelivered": m.get("redelivered"),
                    "properties": {k: v for k, v in props.items() if k != "headers"}, "headers": headers,
                    "death_reason": deaths[0].get("reason") if deaths else None, "death_count": deaths[0].get("count") if deaths else 0,
                    "json": _json(body),
                })
        return out

    async def nodes(self) -> list[dict]:
        return [
            {"name": n["name"], "running": n.get("running", False), "mem_used": n.get("mem_used"), "mem_limit": n.get("mem_limit"), "mem_alarm": n.get("mem_alarm"),
             "disk_free": n.get("disk_free"), "disk_free_limit": n.get("disk_free_limit"), "disk_free_alarm": n.get("disk_free_alarm"),
             "fd_used": n.get("fd_used"), "fd_total": n.get("fd_total"), "partitions": n.get("partitions", [])}
            for n in (await self.get("/nodes") or [])
        ]


def _json(body: str) -> Any:
    try:
        return json.loads(body)
    except (ValueError, TypeError):
        return None


def _queue(x: dict) -> dict:
    return {
        "name": x["name"], "durable": x.get("durable"), "exclusive": x.get("exclusive"), "auto_delete": x.get("auto_delete"),
        "type": x.get("type", "classic"), "arguments": x.get("arguments") or {}, "policy": x.get("policy"),
        "effective": x.get("effective_policy_definition") or {}, "node": (x.get("node") or "").replace("rabbit@", ""),
        "state": x.get("state"), "storage_version": x.get("storage_version"),
        "messages": x.get("messages", 0) or 0, "ready": x.get("messages_ready", 0) or 0, "unacked": x.get("messages_unacknowledged", 0) or 0,
        "persistent": x.get("messages_persistent", 0) or 0, "consumers": x.get("consumers", 0) or 0,
        "memory": x.get("memory"), "paged_out": x.get("messages_paged_out"), "ram": x.get("messages_ram"),
        "mirrors": [n.replace("rabbit@", "") for n in x.get("slave_nodes") or []],
        "synced_mirrors": [n.replace("rabbit@", "") for n in x.get("synchronised_slave_nodes") or []],
        "consumer_utilisation": x.get("consumer_utilisation"),
        "mirror_count": len(x.get("slave_nodes") or []),
        "synced_mirror_count": len(x.get("synchronised_slave_nodes") or []),
        "unsynced_mirror_count": len(x.get("slave_nodes") or []) - len(x.get("synchronised_slave_nodes") or []),
    }


def _exchange(x: dict) -> dict:
    return {"name": x["name"], "type": x.get("type"), "durable": x.get("durable"), "auto_delete": x.get("auto_delete"), "internal": x.get("internal"), "arguments": x.get("arguments") or {}}


def _binding(x: dict) -> dict:
    return {"source": x["source"], "destination": x["destination"], "destination_type": x.get("destination_type"), "routing_key": x.get("routing_key", ""), "arguments": x.get("arguments") or {}}


# ------------------------------------------------------------ AMQP (sync, run in threads)

def bulk_publish(host: str, port: int, vhost: str, user: str, password: str, messages: list[dict]) -> int:
    """Publish many messages with confirms. Each message: {exchange, routing_key, body, properties}."""
    import pika

    params = pika.ConnectionParameters(host, port, virtual_host=vhost, credentials=pika.PlainCredentials(user, password), heartbeat=30, blocked_connection_timeout=20)
    conn = pika.BlockingConnection(params)
    try:
        ch = conn.channel()
        ch.confirm_delivery()
        n = 0
        for m in messages:
            props = m.get("properties") or {}
            bp = pika.BasicProperties(
                delivery_mode=props.get("delivery_mode", 2), message_id=props.get("message_id"), headers=props.get("headers"),
                content_type=props.get("content_type", "application/json"), expiration=props.get("expiration"), priority=props.get("priority"),
                timestamp=props.get("timestamp"), correlation_id=props.get("correlation_id"),
            )
            body = m.get("body", "")
            ch.basic_publish(m.get("exchange", ""), m.get("routing_key", ""), body.encode() if isinstance(body, str) else body, bp)
            n += 1
        return n
    finally:
        try:
            conn.close()
        except Exception:
            pass
