"""The order pipeline: a small production system running on the lab's cluster.

    orders ──► topic exchange `orders` (order.created.<region>) ──► billing   (queue home: rmq2)
                                                                ├─► shipping  (rmq3)
                                                                ├─► email     (rmq1)
                                                                └─► reporting (rmq1, drained in batches)

Every role is the same program (``python app.py <role>``) with three endpoints:

* ``GET /_stats``  what it's doing right now, for the lab's scenario drawer
* ``POST /_chaos`` faults the lab injects for experiments and incidents
* ``GET /metrics`` Prometheus metrics, scraped by VictoriaMetrics

Consumers apply each order to the lab's ledger-like in-memory set and report
duplicates, so "processed twice" is a number on a chart, not a guess.
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import sys
import threading
import time
from collections import deque

import pika
import requests
import uvicorn
from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

log = logging.getLogger("pipeline")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("pika").setLevel(logging.ERROR)

ROLE = (sys.argv[1] if len(sys.argv) > 1 else os.getenv("PIPELINE_ROLE", "orders")).lower()
VHOST = os.getenv("PIPELINE_VHOST", "pipeline")
USER = os.getenv("PIPELINE_USER", "guest")
PASSWORD = os.getenv("PIPELINE_PASSWORD", "guest")
NODES = [n.strip() for n in os.getenv("AMQP_NODES", "rmq1:5672,rmq2:5672,rmq3:5672").split(",") if n.strip()]
MGMT = os.getenv("PIPELINE_MGMT_URL", "http://rmq1:15672/api")
REGIONS = ["eu", "us", "apac"]
CONSUMERS = {"billing": "rmq2", "shipping": "rmq3", "email": "rmq1", "reporting": "rmq1"}

PUBLISHED = Counter("pipeline_published_total", "Orders published", ["role"])
CONFIRMED = Counter("pipeline_confirmed_total", "Publishes confirmed by the broker", ["role"])
NACKED = Counter("pipeline_nacked_total", "Publishes nacked or returned by the broker", ["role", "reason"])
PUBLISH_ERRORS = Counter("pipeline_publish_errors_total", "Publishes that raised", ["role", "error"])
BLOCKED = Gauge("pipeline_connection_blocked", "1 while the broker has blocked this publisher (resource alarm)", ["role"])
CONNECTIONS = Counter("pipeline_connections_opened_total", "AMQP connections this role opened", ["role"])
PROCESSED = Counter("pipeline_processed_total", "Orders processed and acked", ["role"])
FAILED = Counter("pipeline_failed_total", "Orders whose processing raised", ["role", "action"])
DUPLICATES = Counter("pipeline_duplicates_total", "Orders processed more than once", ["role"])
REDELIVERED = Counter("pipeline_redelivered_total", "Deliveries flagged redelivered", ["role"])
LATENCY = Histogram("pipeline_end_to_end_seconds", "Publish to processed", ["role"], buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300))
WORKERS_UP = Gauge("pipeline_workers_connected", "Worker connections currently open", ["role"])

DEFAULT_CHAOS = {
    # publisher
    "rate": float(os.getenv("PIPELINE_RATE", "40")),
    "transient": False,  # publish with delivery_mode 1
    "confirms": True,
    "connection_per_publish": False,
    "mandatory": True,  # publish with mandatory=True, so unroutable orders come back instead of vanishing
    "routing_key": None,  # override, e.g. "order.created.v2.{region}"; {region} is filled in
    "ha_pattern": None,  # (orders role) re-point the ha-pipeline policy at these queues
    # consumers
    "slow_ms": 10,
    "prefetch": 20,
    "poison_every": 0,  # every Nth order fails to process
    "on_error": "reject",  # reject (dead-letter) | requeue (poison loop) | ack (drop)
    "stopped": False,
    "ack_delay_ms": 0,  # hold each ack this long (a stuck batch)
    "binding": None,  # rebind this consumer's queue with another key
    "workers": 2,
    "hoarder": False,  # worker 0 is an old build: prefetch 0 (unlimited) and slow
    "node": None,  # pin this service's connections to one node, e.g. "rmq1"
}

# Each team bound its own queue; email's binding is the strict one.
BINDINGS = {"billing": "order.created.#", "shipping": "order.created.#", "email": "order.created.*", "reporting": "order.created.#"}
HA_PATTERN = "^(billing|shipping|email|reporting)$"


def role_defaults() -> dict:
    d = dict(DEFAULT_CHAOS)
    if ROLE == "reporting":
        d |= {"workers": 1, "prefetch": 500, "slow_ms": 0}
    return d


class State:
    def __init__(self) -> None:
        self.chaos = role_defaults()
        self.lock = threading.Lock()
        self.counts = {"published": 0, "confirmed": 0, "nacked": 0, "errors": 0, "processed": 0, "failed": 0, "duplicates": 0, "redelivered": 0, "reconnects": 0}
        self.recent = deque(maxlen=60)  # (time, processed or published)
        self.seen: set[str] = set()
        self.last_error: str | None = None
        self.blocked = False
        self.connected_to: list[str] = []
        self.started = time.time()

    def bump(self, key: str, n: int = 1) -> None:
        with self.lock:
            self.counts[key] += n


S = State()


def params(node: str) -> pika.ConnectionParameters:
    host, port = node.split(":") if ":" in node else (node, "5672")
    return pika.ConnectionParameters(host, int(port), VHOST, pika.PlainCredentials(USER, PASSWORD), heartbeat=20,
                                     blocked_connection_timeout=None, connection_attempts=1, socket_timeout=5,
                                     client_properties={"connection_name": f"pipeline-{ROLE}"})


def connect(prefer: str | None = None) -> pika.BlockingConnection:
    """Try the preferred node, then the others: what a production client with a node list does."""
    order = ([n for n in NODES if prefer and n.startswith(prefer)] + [n for n in NODES if not (prefer and n.startswith(prefer))]) or NODES
    last = None
    for node in order:
        try:
            conn = pika.BlockingConnection(params(node))
            CONNECTIONS.labels(ROLE).inc()
            conn.add_on_connection_blocked_callback(lambda *_: _blocked(True))
            conn.add_on_connection_unblocked_callback(lambda *_: _blocked(False))
            return conn
        except Exception as e:
            last = e
    raise ConnectionError(f"no node reachable: {last}")


def _blocked(v: bool) -> None:
    S.blocked = v
    BLOCKED.labels(ROLE).set(1 if v else 0)


# ---------------------------------------------------------------- topology


def mgmt(method: str, path: str, body: dict | None = None) -> requests.Response:
    for base in [MGMT] + [f"http://{n.split(':')[0]}:15672/api" for n in NODES]:
        try:
            return requests.request(method, base + path, json=body, auth=(USER, PASSWORD), timeout=5)
        except requests.RequestException:
            continue
    raise ConnectionError("management API unreachable")


def ensure_topology() -> None:
    """Idempotent: the orders role declares the pipeline's vhost, exchanges, queues and policy."""
    v = VHOST
    mgmt("PUT", f"/vhosts/{v}")
    mgmt("PUT", f"/permissions/{v}/{USER}", {"configure": ".*", "write": ".*", "read": ".*"})
    mgmt("PUT", f"/exchanges/{v}/orders", {"type": "topic", "durable": True})
    mgmt("PUT", f"/exchanges/{v}/orders.dlx", {"type": "fanout", "durable": True})
    mgmt("PUT", f"/queues/{v}/orders.dead", {"durable": True, "node": "rabbit@rmq1"})
    mgmt("POST", f"/bindings/{v}/e/orders.dlx/q/orders.dead", {"routing_key": ""})
    for q, node in CONSUMERS.items():
        mgmt("PUT", f"/queues/{v}/{q}", {"durable": True, "node": f"rabbit@{node}"})
        mgmt("POST", f"/bindings/{v}/e/orders/q/{q}", {"routing_key": BINDINGS[q]})
    set_ha(HA_PATTERN)


def set_ha(pattern: str) -> None:
    mgmt("PUT", f"/policies/{VHOST}/ha-pipeline", {
        "pattern": pattern, "apply-to": "queues", "priority": 0,
        "definition": {"ha-mode": "exactly", "ha-params": 2, "ha-sync-mode": "automatic", "dead-letter-exchange": "orders.dlx"},
    })


def _ok(r: requests.Response, what: str) -> None:
    if r.status_code >= 400:
        raise RuntimeError(f"{what}: HTTP {r.status_code} {r.text[:200]}")


def recreate_queue(q: str) -> None:
    _ok(mgmt("DELETE", f"/queues/{VHOST}/{q}"), f"delete {q}")
    _ok(mgmt("PUT", f"/queues/{VHOST}/{q}", {"durable": True, "node": f"rabbit@{CONSUMERS[q]}"}), f"declare {q}")
    _ok(mgmt("POST", f"/bindings/{VHOST}/e/orders/q/{q}", {"routing_key": BINDINGS[q]}), f"bind {q}")
    log.info("recreated queue %s", q)


def wait_for_cluster(timeout_s: float = 180) -> bool:
    """True once every node is running (a reset may still be starting one)."""
    end = time.time() + timeout_s
    while time.time() < end:
        try:
            nodes = mgmt("GET", "/nodes").json()
            if len(nodes) >= 3 and all(n.get("running") for n in nodes):
                return True
        except Exception:
            pass
        time.sleep(2)
    return False


def after_reset(recreate: list[str]) -> None:
    """Orders role, in the background: once the cluster is whole, start afresh any queue the
    drill left unmirrored, re-declare the topology (so nothing a drill deleted stays gone),
    then move leaders home."""
    if not wait_for_cluster():
        log.warning("cluster not whole after reset; skipping queue repair")
        return
    for q in recreate:
        for attempt in range(5):
            try:
                recreate_queue(q)
                break
            except Exception as e:
                log.warning("could not recreate %s (attempt %d): %s", q, attempt + 1, e)
                time.sleep(3)
    try:
        ensure_topology()
    except Exception as e:
        log.warning("ensure_topology after reset failed: %s", e)
    restore_leaders()


def restore_leaders() -> None:
    """Move each mirrored queue's leader back to its home node, if a restart moved it.

    The 3.x way: a temporary, higher-priority `ha-mode: nodes` policy naming only the
    home node makes RabbitMQ sync a mirror there and migrate the leader to it; then
    the temporary policy goes and `ha-pipeline` adds the second copy back."""
    for q, home in CONSUMERS.items():
        try:
            info = mgmt("GET", f"/queues/{VHOST}/{q}").json()
            if info.get("node") == f"rabbit@{home}" or not info.get("policy"):
                continue
            name = f"lab-move-{q}"
            mgmt("PUT", f"/policies/{VHOST}/{name}", {
                "pattern": f"^{q}$", "apply-to": "queues", "priority": 10,
                "definition": {"ha-mode": "nodes", "ha-params": [f"rabbit@{home}"], "ha-sync-mode": "automatic", "dead-letter-exchange": "orders.dlx"},
            })
            for _ in range(30):
                time.sleep(1)
                if mgmt("GET", f"/queues/{VHOST}/{q}").json().get("node") == f"rabbit@{home}":
                    break
            mgmt("DELETE", f"/policies/{VHOST}/{name}")
            log.info("moved %s's leader back to %s", q, home)
        except Exception as e:  # best effort: a reset must not fail because of this
            log.warning("could not move %s back to %s: %s", q, home, e)


# ---------------------------------------------------------------- publisher


def publisher() -> None:
    seq = 0
    conn = ch = None
    next_at = time.monotonic()
    while True:
        rate = float(S.chaos["rate"])
        if rate <= 0:
            time.sleep(0.5)
            next_at = time.monotonic()
            continue
        # Pace by the clock, not by sleeping after each publish: a confirm round trip
        # shouldn't lower the rate.
        now = time.monotonic()
        if now < next_at:
            time.sleep(next_at - now)
        next_at = max(next_at + 1.0 / rate, time.monotonic() - 1.0)
        try:
            if conn is None or conn.is_closed or S.chaos["connection_per_publish"]:
                if conn is not None and conn.is_open:
                    conn.close()
                conn = connect(prefer=S.chaos["node"])
                ch = conn.channel()
                if S.chaos["confirms"]:
                    ch.confirm_delivery()
                S.connected_to = [str(conn._impl.params.host)]
            seq += 1
            region = REGIONS[seq % len(REGIONS)]
            body = json.dumps({"id": f"ord-{seq}", "seq": seq, "region": region, "amount": round(random.uniform(5, 500), 2), "ts": time.time()})
            key = S.chaos["routing_key"].replace("{region}", region) if S.chaos["routing_key"] else f"order.created.{region}"
            props = pika.BasicProperties(delivery_mode=1 if S.chaos["transient"] else 2, message_id=f"ord-{seq}", content_type="application/json")
            ch.basic_publish("orders", key, body.encode(), props, mandatory=bool(S.chaos["mandatory"]))
            PUBLISHED.labels(ROLE).inc()
            S.bump("published")
            if S.chaos["confirms"]:
                CONFIRMED.labels(ROLE).inc()
                S.bump("confirmed")
            S.recent.append(time.time())
        except pika.exceptions.UnroutableError:
            NACKED.labels(ROLE, "unroutable").inc()
            S.bump("nacked")
        except pika.exceptions.NackError:
            NACKED.labels(ROLE, "nack").inc()
            S.bump("nacked")
        except Exception as e:
            PUBLISH_ERRORS.labels(ROLE, type(e).__name__).inc()
            S.bump("errors")
            S.last_error = f"{type(e).__name__}: {e}"[:300]
            S.bump("reconnects")
            conn = None
            time.sleep(1)
            continue


# ---------------------------------------------------------------- consumers


def worker(index: int) -> None:
    queue = ROLE
    while True:
        if S.chaos["stopped"] or index >= int(S.chaos["workers"]):
            time.sleep(0.5)
            continue
        conn = None
        try:
            conn = connect(prefer=S.chaos["node"] or CONSUMERS.get(ROLE))
            WORKERS_UP.labels(ROLE).inc()
            ch = conn.channel()
            prefetch = int(S.chaos["prefetch"])
            hoarding = bool(S.chaos["hoarder"]) and index == 0
            ch.basic_qos(prefetch_count=0 if hoarding else prefetch)
            if ROLE == "reporting":
                reporting_loop(conn, ch)
                continue
            for method, props, body in ch.consume(queue, inactivity_timeout=0.5):
                if S.chaos["stopped"] or index >= int(S.chaos["workers"]) or int(S.chaos["prefetch"]) != prefetch or (bool(S.chaos["hoarder"]) and index == 0) != hoarding:
                    break
                if method is None:
                    continue
                handle(ch, method, props, body, extra_ms=400 if hoarding else 0)
            try:
                ch.cancel()
            except Exception:
                pass
        except Exception as e:
            S.last_error = f"{type(e).__name__}: {e}"[:300]
            S.bump("reconnects")
            time.sleep(1)
        finally:
            if conn is not None:
                WORKERS_UP.labels(ROLE).dec()
                try:
                    conn.close()
                except Exception:
                    pass


def handle(ch, method, props, body, extra_ms: float = 0) -> None:
    try:
        order = json.loads(body)
    except ValueError:
        order = {"id": "?", "seq": 0, "ts": time.time()}
    if method.redelivered:
        REDELIVERED.labels(ROLE).inc()
        S.bump("redelivered")
    try:
        every = int(S.chaos["poison_every"] or 0)
        if every and int(order.get("seq", 0)) % every == 0:
            raise ValueError(f"cannot process {order.get('id')}: bad address")
        time.sleep((float(S.chaos["slow_ms"]) + extra_ms) / 1000)
        oid = str(order.get("id"))
        with S.lock:
            dup = oid in S.seen
            S.seen.add(oid)
            if len(S.seen) > 200000:
                S.seen.clear()
        if dup:
            DUPLICATES.labels(ROLE).inc()
            S.bump("duplicates")
        if S.chaos["ack_delay_ms"]:
            time.sleep(float(S.chaos["ack_delay_ms"]) / 1000)
        ch.basic_ack(method.delivery_tag)
        PROCESSED.labels(ROLE).inc()
        S.bump("processed")
        S.recent.append(time.time())
        LATENCY.labels(ROLE).observe(max(0.0, time.time() - float(order.get("ts", time.time()))))
    except ValueError as e:
        action = S.chaos["on_error"]
        FAILED.labels(ROLE, action).inc()
        S.bump("failed")
        S.last_error = str(e)
        if action == "requeue":
            ch.basic_nack(method.delivery_tag, requeue=True)
        elif action == "ack":
            ch.basic_ack(method.delivery_tag)
        else:
            ch.basic_reject(method.delivery_tag, requeue=False)


def reporting_loop(conn, ch) -> None:
    """A batch job: every 30 s, drain what's there with basic.get. Queue depth is a sawtooth."""
    while not S.chaos["stopped"]:
        n = 0
        while n < 5000:
            method, props, body = ch.basic_get("reporting")
            if method is None:
                break
            handle(ch, method, props, body)
            n += 1
        for _ in range(60):
            if S.chaos["stopped"]:
                return
            conn.process_data_events(0.5)


def rebind(key: str | None) -> None:
    v = VHOST
    for b in mgmt("GET", f"/queues/{v}/{ROLE}/bindings").json():
        if b["source"] == "orders":
            mgmt("DELETE", f"/bindings/{v}/e/orders/q/{ROLE}/{b['properties_key']}")
    mgmt("POST", f"/bindings/{v}/e/orders/q/{ROLE}", {"routing_key": key or BINDINGS[ROLE]})


# ---------------------------------------------------------------- HTTP


app = FastAPI(title=f"pipeline {ROLE}")


@app.get("/_stats")
def stats() -> dict:
    now = time.time()
    rate = sum(1 for t in S.recent if t > now - 10) / 10
    defaults = role_defaults()
    out = {"role": ROLE, "rate_per_s": round(rate, 1), "counts": S.counts, "chaos": {k: v for k, v in S.chaos.items() if v != defaults.get(k)},
           "blocked": S.blocked, "last_error": S.last_error, "uptime_s": round(now - S.started)}
    out["active"] = bool(out["chaos"]) and set(out["chaos"]) != {"rate"}
    return out


@app.post("/_chaos")
def chaos(body: dict) -> dict:
    if body.get("reset"):
        old = S.chaos.get("binding")
        had_ha = S.chaos.get("ha_pattern")
        S.chaos = role_defaults()
        if old and ROLE in CONSUMERS:
            rebind(None)
        if had_ha and ROLE == "orders":
            set_ha(HA_PATTERN)
            # Queues the drill left unmirrored may have lost transient messages in a
            # node restart. On 3.13.7 such a recovered classic queue stops setting
            # `redelivered` on requeue (course/evidence/redelivered_after_recovery.out),
            # which would break the next drill's evidence: start them afresh.
            recreate = [q for q in CONSUMERS if not re.search(had_ha, q)]
        else:
            recreate = []
        if ROLE == "orders":
            threading.Thread(target=after_reset, args=(recreate,), daemon=True).start()
        return stats()
    for k, v in body.items():
        if k in DEFAULT_CHAOS:
            S.chaos[k] = v
    if "binding" in body and ROLE in CONSUMERS:
        rebind(body["binding"])
    if body.get("ha_pattern") and ROLE == "orders":
        set_ha(body["ha_pattern"])
    return stats()


@app.post("/_load")
def load(body: dict) -> dict:
    S.chaos["rate"] = max(0.0, min(float(body.get("rps", 40)), 2000.0))
    return stats()


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


def main() -> None:
    if ROLE == "orders":
        for _ in range(60):
            try:
                ensure_topology()
                break
            except Exception as e:
                log.info("waiting for the cluster: %s", e)
                time.sleep(2)
        threading.Thread(target=publisher, daemon=True).start()
    elif ROLE in CONSUMERS:
        for _ in range(60):  # wait for orders to declare the topology
            try:
                if mgmt("GET", f"/queues/{VHOST}/{ROLE}").status_code == 200:
                    break
            except Exception:
                pass
            time.sleep(2)
        for i in range(4):
            threading.Thread(target=worker, args=(i,), daemon=True).start()
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8080")), log_level="warning")


if __name__ == "__main__":
    main()
