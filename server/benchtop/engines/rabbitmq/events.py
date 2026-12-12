"""Listen to the broker's own event stream (rabbitmq_event_exchange).

The plugin publishes an AMQP message to ``amq.rabbitmq.event`` in the ``/`` vhost
for every connection, channel, queue, binding and consumer created or closed,
with the vhost in a header. The lab routes each one to the run that owns that
vhost, which is how a check can say "your code opened 200 connections".
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Callable

log = logging.getLogger("benchtop.rabbitmq.events")

# Events whose properties are worth keeping; the rest are counted by type only.
KEEP_PROPS = {
    "connection.created": ("name", "client_properties", "user", "vhost", "peer_host", "node", "channel_max", "frame_max", "timeout"),
    "connection.closed": ("name", "user", "vhost", "node"),
    "channel.created": ("name", "number", "user", "vhost", "pid"),
    "channel.closed": ("name", "pid"),
    "consumer.created": ("consumer_tag", "exclusive", "ack_required", "prefetch_count", "queue", "channel", "arguments"),
    "consumer.deleted": ("consumer_tag", "queue", "channel"),
    "queue.created": ("name", "durable", "auto_delete", "exclusive", "arguments", "type"),
    "queue.deleted": ("name",),
    "exchange.created": ("name", "type", "durable", "auto_delete", "internal", "arguments"),
    "exchange.deleted": ("name",),
    "binding.created": ("source_name", "source_kind", "destination_name", "destination_kind", "routing_key", "arguments"),
    "binding.deleted": ("source_name", "destination_name", "routing_key"),
    "policy.set": ("name", "pattern", "apply_to", "definition", "priority"),
    "policy.cleared": ("name",),
    "alarm.set": ("source", "node"),
    "alarm.cleared": ("source", "node"),
    "node.added": ("node",),
    "node.deleted": ("node",),
}


def _plain(v):
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace")
    if isinstance(v, dict):
        return {(k.decode() if isinstance(k, bytes) else k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return v


class EventListener:
    """A daemon thread that consumes ``amq.rabbitmq.event`` with a server-named queue."""

    def __init__(self, host: str, port: int, user: str, password: str, deliver: Callable[[str | None, dict], None]):
        self.host, self.port, self.user, self.password = host, port, user, password
        self.deliver = deliver
        self.loop: asyncio.AbstractEventLoop | None = None
        self.connected = False
        self.stopping = False
        self.received = 0

    def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        threading.Thread(target=self._run, name="broker-events", daemon=True).start()

    def _run(self) -> None:
        import pika

        while not self.stopping:
            try:
                params = pika.ConnectionParameters(self.host, self.port, "/", pika.PlainCredentials(self.user, self.password),
                                                   heartbeat=30, client_properties={"connection_name": "rabbitmq-lab events"})
                conn = pika.BlockingConnection(params)
                ch = conn.channel()
                q = ch.queue_declare("", exclusive=True, auto_delete=True, arguments={"x-max-length": 50000}).method.queue
                ch.queue_bind(q, "amq.rabbitmq.event", "#")
                self.connected = True
                log.info("listening to broker events")
                for method, props, _ in ch.consume(q, auto_ack=True, inactivity_timeout=1):
                    if self.stopping:
                        break
                    if method is None:
                        continue
                    self.received += 1
                    headers = _plain(props.headers or {})
                    kind = method.routing_key
                    vhost = headers.get("vhost")
                    keep = KEEP_PROPS.get(kind)
                    ev = {"type": kind, "time": time.time(), "props": {k: headers[k] for k in keep if k in headers} if keep else {}}
                    if self.loop:
                        self.loop.call_soon_threadsafe(self.deliver, vhost, ev)
            except Exception as e:  # broker restarting, node down: keep trying
                self.connected = False
                log.warning("event listener disconnected: %s", e)
                time.sleep(2)


class Tracer:
    """Exact per-run counts from the firehose (``amq.rabbitmq.trace`` in the run's vhost).

    With tracing on, the broker copies every publish and every delivery in the vhost
    to the trace exchange, with headers naming the user, exchange, routing keys,
    the queues it was routed to and whether a delivery was a redelivery. Unlike the
    management statistics, nothing is lost when a program closes its channel
    within the same second it opened it."""

    MAX_RECORDS = 60000

    def __init__(self, host: str, port: int, vhost: str, user: str, password: str):
        self.host, self.port, self.vhost, self.user, self.password = host, port, vhost, user, password
        self.records: list[dict] = []
        self.ready = threading.Event()
        self.stopping = threading.Event()
        self.done = threading.Event()
        self.error: str | None = None
        self.t0 = time.monotonic()

    def start(self) -> None:
        threading.Thread(target=self._run, name=f"trace-{self.vhost}", daemon=True).start()

    def _run(self) -> None:
        import pika

        try:
            params = pika.ConnectionParameters(self.host, self.port, self.vhost, pika.PlainCredentials(self.user, self.password),
                                               heartbeat=30, client_properties={"connection_name": "rabbitmq-lab tracer"})
            conn = pika.BlockingConnection(params)
            ch = conn.channel()
            # `lab.` queues are the lab's own; snapshots and checks ignore them.
            q = ch.queue_declare("lab.trace", exclusive=True, auto_delete=True).method.queue
            ch.queue_bind(q, "amq.rabbitmq.trace", "#")
            self.ready.set()
            idle = 0
            for method, props, body in ch.consume(q, auto_ack=True, inactivity_timeout=0.2):
                if method is None:
                    idle += 1
                    if self.stopping.is_set() and idle >= 2:
                        break
                    continue
                idle = 0
                if len(self.records) >= self.MAX_RECORDS:
                    continue
                h = _plain(props.headers or {})
                kind, _, target = method.routing_key.partition(".")
                inner = h.get("properties") or {}
                self.records.append({
                    "kind": kind, "target": target, "user": h.get("user"), "exchange": h.get("exchange_name"),
                    "routing_keys": h.get("routing_keys") or [], "routed_queues": h.get("routed_queues") or [],
                    "redelivered": bool(h.get("redelivered")), "node": h.get("node"),
                    "message_id": inner.get("message_id"), "delivery_mode": inner.get("delivery_mode"),
                    "body": (body or b"")[:300].decode("utf-8", "replace"), "t": round((time.monotonic() - self.t0) * 1000, 1),
                })
            try:
                conn.close()
            except Exception:
                pass
        except Exception as e:
            self.error = str(e)
            log.warning("tracer for %s failed: %s", self.vhost, e)
            self.ready.set()
        finally:
            self.done.set()

    def stop(self, timeout: float = 5) -> None:
        self.stopping.set()
        self.done.wait(timeout)
