"""The order platform: a small production system on the lab's Kafka cluster, for the
Kafka course's incidents and experiments.

One process runs the Python services as threads and starts the two Java ones:

- checkout       the load generator: places orders (Avro, Schema Registry framed) on
                 ``orders`` keyed by order id, with a ``source`` header (web or partner),
                 and writes each order's ``created`` update to ``order-updates``.
- payments       consumer group ``payments`` on ``orders`` (three members): charges each
                 order through the payment provider (a stub with a latency setting),
                 records the charge, writes ``paid`` to ``order-updates``, commits after
                 each batch. ``max.poll.interval.ms`` is 10 s.
- notifications  consumer group ``notifications`` on ``orders``: sends confirmation emails.
- fulfilment     Kafka Streams (Java, ``java/Fulfilment.java``): joins ``created`` and
                 ``paid`` per order within two minutes and writes ``shipments``.
- ledger         reads ``paid`` updates (group ``ledger``) and writes one ledger entry per
                 payment to ``ledger-entries`` in transactions (read-process-write).
- dashboard      read_committed consumer of ``ledger-entries``: revenue so far.
- warehouse-sink a Kafka Connect FileStreamSink of ``shipments`` into the warehouse file.
- partner-api    (Java, ``java/PartnerApi.java``) relays partner orders' ``created``
                 updates; it runs only while its release (a fault) is active.

``/svc/<service>/_stats``, ``/_chaos`` and ``/_load`` are the platform's scenario contract;
``/metrics`` is scraped by VictoriaMetrics. A reset heals every service and checks it.
"""

from __future__ import annotations

import collections
import json
import logging
import os
import random
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
from confluent_kafka import Consumer, KafkaError, KafkaException, Producer, TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroDeserializer, AvroSerializer
from confluent_kafka.serialization import MessageField, SerializationContext
from fastapi import FastAPI, HTTPException

import trials
from fastapi.responses import PlainTextResponse

log = logging.getLogger("orders")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)

HERE = Path(__file__).resolve().parent
BOOT = os.environ.get("KAFKA_BOOTSTRAP", "kafka1:9092,kafka2:9092,kafka3:9092")
USER = os.environ.get("KAFKA_USERNAME", "admin")
PASSWORD = os.environ.get("KAFKA_PASSWORD", "admin-secret")
REGISTRY = os.environ.get("ORDERS_REGISTRY_URL", "http://registry:8080/apis/ccompat/v7")
CONNECT = os.environ.get("ORDERS_CONNECT_URL", "http://connect:8083")
WAREHOUSE_FILE = os.environ.get("ORDERS_WAREHOUSE_FILE", "/var/lib/benchtop/kafka-connect/warehouse/shipments.txt")
WAREHOUSE_FILE_REMOTE = os.environ.get("ORDERS_WAREHOUSE_FILE_REMOTE", WAREHOUSE_FILE)
KAFKA_HOME = os.environ.get("KAFKA_HOME", "/opt/kafka")
CONF = {"bootstrap.servers": BOOT, "security.protocol": "SASL_PLAINTEXT", "sasl.mechanism": "SCRAM-SHA-512",
        "sasl.username": USER, "sasl.password": PASSWORD}
TOPICS = {"orders": 6, "order-updates": 6, "ledger-entries": 3, "shipments": 3}
TENANTS = ["acme", "globex", "initech", "umbrella", "hooli", "stark", "wayne", "wonka", "tyrell", "cyberdyne", "soylent", "aperture"]
SERVICES = ["checkout", "payments", "notifications", "fulfilment", "ledger", "dashboard", "warehouse-sink", "partner-api", "lab"]

ORDER_V1 = json.dumps({"type": "record", "name": "Order", "namespace": "shop", "fields": [
    {"name": "order_id", "type": "string"}, {"name": "tenant", "type": "string"},
    {"name": "amount_cents", "type": "int"}, {"name": "placed_at", "type": "long"}]})
# What the broken producer deploy registered: amount became a string, under the wrong subject.
ORDER_BAD = json.dumps({"type": "record", "name": "Order", "namespace": "shop", "fields": [
    {"name": "order_id", "type": "string"}, {"name": "tenant", "type": "string"},
    {"name": "amount_cents", "type": "string"}, {"name": "placed_at", "type": "long"}, {"name": "currency", "type": "string"}]})

DEFAULTS: dict[str, dict[str, Any]] = {
    "checkout": {"rate": float(os.environ.get("ORDERS_RPS", "4")), "partner_share": 0.25},
    "payments": {"provider_latency_ms": 40, "batch": 5, "max_poll_interval_ms": 10000},
    "notifications": {"renamed": False},
    "fulfilment": {},
    "ledger": {"hang": False},
    "dashboard": {},
    "warehouse-sink": {"drop_plain_json": False},
    "partner-api": {"release": False},
    "lab": {},
}

SINK_CONFIG = {"connector.class": "org.apache.kafka.connect.file.FileStreamSinkConnector", "topics": "shipments", "file": WAREHOUSE_FILE_REMOTE,
               "tasks.max": "1", "key.converter": "org.apache.kafka.connect.storage.StringConverter",
               "value.converter": "org.apache.kafka.connect.json.JsonConverter", "value.converter.schemas.enable": "true",
               "errors.tolerance": "none", "consumer.override.auto.offset.reset": "latest"}


class State:
    def __init__(self) -> None:
        self.chaos = {k: dict(v) for k, v in DEFAULTS.items()}
        self.counts: dict[str, collections.Counter] = {s: collections.Counter() for s in SERVICES}
        self.charges: collections.Counter = collections.Counter()  # order id -> times charged
        self.revenue_cents = 0
        self.dashboard_updated = 0.0
        self.ready = False
        self.setup_error = ""
        self.java: dict[str, subprocess.Popen] = {}
        self.hung: Producer | None = None
        self.hung_since = 0.0
        self.lock = threading.Lock()
        self.stop: dict[str, threading.Event] = {}
        self.threads: dict[str, list[threading.Thread]] = {}


S = State()


def count(svc: str, what: str, n: int = 1) -> None:
    with S.lock:
        S.counts[svc][what] += n


def provider_charge(order_id: str) -> None:
    """The payment provider: a remote API with a latency the faults can change."""
    time.sleep(max(0.0, random.gauss(S.chaos["payments"]["provider_latency_ms"], S.chaos["payments"]["provider_latency_ms"] * 0.1)) / 1000)
    with S.lock:
        S.charges[order_id] += 1
        if S.charges[order_id] > 1:
            S.counts["payments"]["duplicate_charges"] += 1


# ---------------------------------------------------------------------------- set-up

def setup() -> None:
    admin = AdminClient(CONF)
    for _ in range(120):
        try:
            existing = admin.list_topics(timeout=5).topics
            break
        except KafkaException:
            time.sleep(2)
    else:
        raise RuntimeError("Kafka unreachable")
    new = [NewTopic(t, n, 3) for t, n in TOPICS.items() if t not in existing]
    for t, f in (admin.create_topics(new) if new else {}).items():
        try:
            f.result(30)
        except KafkaException as e:
            if "TOPIC_ALREADY_EXISTS" not in str(e):
                raise
    Path(WAREHOUSE_FILE).parent.mkdir(parents=True, exist_ok=True)
    Path(WAREHOUSE_FILE).touch()
    # Connect's sink appends here under its own UID (another pod on Kubernetes).
    for p in (Path(WAREHOUSE_FILE).parent, Path(WAREHOUSE_FILE)):
        try:
            p.chmod(0o777 if p.is_dir() else 0o666)
        except OSError:
            pass


# ---------------------------------------------------------------------------- services

def checkout(stop: threading.Event) -> None:
    sr = SchemaRegistryClient({"url": REGISTRY})
    ser = AvroSerializer(sr, ORDER_V1)
    p = Producer(CONF | {"linger.ms": 10, "enable.idempotence": True, "acks": "all"})
    next_at = time.monotonic()
    while not stop.is_set():
        rate = S.chaos["checkout"]["rate"]
        if rate <= 0:
            time.sleep(0.5)
            continue
        next_at += random.expovariate(rate)
        time.sleep(max(0.0, next_at - time.monotonic()))
        if time.monotonic() - next_at > 5:
            next_at = time.monotonic()
        oid = "o-" + uuid.uuid4().hex[:10]
        source = "partner" if random.random() < S.chaos["checkout"]["partner_share"] else "web"
        order = {"order_id": oid, "tenant": random.choice(TENANTS), "amount_cents": random.randint(500, 25000), "placed_at": int(time.time() * 1000)}
        try:
            p.produce("orders", key=oid, value=ser(order, SerializationContext("orders", MessageField.VALUE)), headers=[("source", source.encode())])
            # Partner orders' "created" update comes from partner-api once it is released.
            if not (source == "partner" and S.chaos["partner-api"]["release"]):
                p.produce("order-updates", key=oid, value=json.dumps({"order_id": oid, "status": "created", "source": source}))
            count("checkout", f"orders_{source}")
        except (BufferError, KafkaException) as e:
            count("checkout", "errors")
            log.warning("checkout: %s", e)
        p.poll(0)
    p.flush(10)


def bulk_import(stop: threading.Event, seconds: float, rate: float) -> None:
    """tenant-hot-key: a bulk import of one tenant's orders, keyed by tenant id."""
    sr = SchemaRegistryClient({"url": REGISTRY})
    ser = AvroSerializer(sr, ORDER_V1)
    p = Producer(CONF | {"linger.ms": 20})
    end = time.time() + seconds
    while not stop.is_set() and time.time() < end:
        oid = "o-" + uuid.uuid4().hex[:10]
        order = {"order_id": oid, "tenant": "acme", "amount_cents": random.randint(500, 3000), "placed_at": int(time.time() * 1000)}
        p.produce("orders", key="acme", value=ser(order, SerializationContext("orders", MessageField.VALUE)), headers=[("source", b"import")])
        count("checkout", "orders_import")
        p.poll(0)
        time.sleep(1 / rate)
    p.flush(10)


def payments(stop: threading.Event, member: int) -> None:
    sr = SchemaRegistryClient({"url": REGISTRY})
    de = AvroDeserializer(sr, ORDER_V1)
    out = Producer(CONF | {"linger.ms": 5})
    c = Consumer(CONF | {"group.id": "payments", "client.id": f"payments-{member}", "enable.auto.commit": False, "auto.offset.reset": "earliest",
                         "max.poll.interval.ms": int(S.chaos["payments"]["max_poll_interval_ms"]), "session.timeout.ms": 10000,
                         "partition.assignment.strategy": "cooperative-sticky"})
    c.subscribe(["orders"])
    while not stop.is_set():
        msgs = c.consume(int(S.chaos["payments"]["batch"]), timeout=1)
        if not msgs:
            continue
        done = []
        stuck = False
        for m in msgs:
            if m.error():
                if m.error().code() == KafkaError._MAX_POLL_EXCEEDED:
                    count("payments", "max_poll_exceeded")
                    log.warning("payments-%d: %s", member, m.error())
                continue
            try:
                order = de(m.value(), SerializationContext("orders", MessageField.VALUE))
            except Exception as e:
                # A record this consumer cannot read: retry it forever (seek back), as the
                # service was written. Every other partition carries on.
                count("payments", "deserialization_errors")
                log.error("payments-%d: cannot deserialize orders[%d]@%d: %s", member, m.partition(), m.offset(), str(e)[:160])
                c.seek(TopicPartition("orders", m.partition(), m.offset()))
                time.sleep(1)
                stuck = True
                break
            provider_charge(order["order_id"])
            out.produce("order-updates", key=order["order_id"], value=json.dumps({"order_id": order["order_id"], "status": "paid", "tenant": order["tenant"], "amount_cents": order["amount_cents"]}))
            count("payments", "charged")
            done.append(m)
        out.poll(0)
        if done:
            try:
                c.commit(asynchronous=False, offsets=[TopicPartition("orders", m.partition(), m.offset() + 1) for m in done])
            except KafkaException as e:
                count("payments", "commit_failures")
                log.warning("payments-%d: commit failed: %s", member, e)
        if stuck:
            continue
    c.close()
    out.flush(5)


def notifications(stop: threading.Event) -> None:
    renamed = S.chaos["notifications"]["renamed"]
    group = "notifications-v2" if renamed else "notifications"
    # The cleanup moved the config to a new file and lost auto.offset.reset=earliest.
    reset = "latest" if renamed else "earliest"
    c = Consumer(CONF | {"group.id": group, "auto.offset.reset": reset, "enable.auto.commit": True, "auto.commit.interval.ms": 1000})
    c.subscribe(["orders"])
    while not stop.is_set():
        m = c.poll(0.5)
        if m is None or m.error():
            continue
        count("notifications", "emails_sent")
    c.close()


def ledger(stop: threading.Event) -> None:
    """Read-process-write: one ledger entry per payment, offsets committed in the transaction."""
    c = Consumer(CONF | {"group.id": "ledger", "enable.auto.commit": False, "auto.offset.reset": "earliest", "isolation.level": "read_committed"})
    p = Producer(CONF | {"transactional.id": "ledger-writer", "transaction.timeout.ms": 60000})
    p.init_transactions(30)
    c.subscribe(["order-updates"])
    while not stop.is_set():
        msgs = c.consume(50, timeout=1)
        msgs = [m for m in msgs if not m.error()]
        if not msgs:
            continue
        p.begin_transaction()
        n = 0
        for m in msgs:
            try:
                u = json.loads(m.value())
            except ValueError:
                continue
            if u.get("status") == "paid":
                p.produce("ledger-entries", key=u["order_id"], value=json.dumps({"order_id": u["order_id"], "amount_cents": u.get("amount_cents", 0), "at": int(time.time() * 1000)}))
                n += 1
        p.send_offsets_to_transaction(c.position(c.assignment()), c.consumer_group_metadata())
        p.commit_transaction(30)
        count("ledger", "entries", n)
    c.close()


def hang_transaction() -> None:
    """ledger-txn-hang: a reconciliation run opens a transaction on every partition of
    ledger-entries, writes, and stalls without committing or aborting."""
    p = Producer(CONF | {"transactional.id": f"ledger-reconcile-{uuid.uuid4().hex[:6]}", "transaction.timeout.ms": 900000})
    p.init_transactions(30)
    p.begin_transaction()
    for part in range(TOPICS["ledger-entries"]):
        p.produce("ledger-entries", key="reconcile", value=json.dumps({"order_id": "reconcile", "amount_cents": 0, "at": int(time.time() * 1000)}), partition=part)
    p.flush(10)
    S.hung, S.hung_since = p, time.time()
    log.warning("ledger: reconciliation transaction opened and stalled")


def dashboard(stop: threading.Event) -> None:
    c = Consumer(CONF | {"group.id": "dashboard", "isolation.level": "read_committed", "auto.offset.reset": "earliest", "enable.auto.commit": True})
    c.subscribe(["ledger-entries"])
    while not stop.is_set():
        m = c.poll(0.5)
        if m is None or m.error():
            continue
        try:
            S.revenue_cents += int(json.loads(m.value()).get("amount_cents", 0))
        except ValueError:
            pass
        S.dashboard_updated = time.time()
        count("dashboard", "entries_read")
    c.close()


def express_shipments(stop: threading.Event) -> None:
    """sink-drops-plain-json: a new express service writes shipments as plain JSON, without
    the schema envelope the sink's JsonConverter expects."""
    p = Producer(CONF | {"linger.ms": 10})
    while not stop.is_set():
        oid = "o-" + uuid.uuid4().hex[:10]
        p.produce("shipments", key=oid, value=json.dumps({"order_id": oid, "source": "express", "shipped_at": int(time.time() * 1000)}))
        count("warehouse-sink", "express_shipments")
        p.poll(0)
        time.sleep(1.0)
    p.flush(5)


# ---------------------------------------------------------------------------- Java services

def java(name: str, cls: str) -> None:
    if name in S.java and S.java[name].poll() is None:
        return
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "KAFKA_BOOTSTRAP": BOOT, "KAFKA_USERNAME": USER, "KAFKA_PASSWORD": PASSWORD,
           "JAVA_TOOL_OPTIONS": "-XX:+UseSerialGC -Xmx256m", "HOME": "/tmp"}
    if os.environ.get("JAVA_HOME"):
        env["JAVA_HOME"] = os.environ["JAVA_HOME"]
    log_file = open(f"/tmp/orders-{name}.log", "ab")
    S.java[name] = subprocess.Popen(["java", f"-Dlog4j2.configurationFile={KAFKA_HOME}/config/tools-log4j2.yaml", "-cp", f"{KAFKA_HOME}/libs/*", str(HERE / "java" / f"{cls}.java")],
                                    env=env, stdout=log_file, stderr=subprocess.STDOUT)
    log.info("started %s (pid %s)", name, S.java[name].pid)


def stop_java(name: str) -> None:
    p = S.java.pop(name, None)
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()


# ---------------------------------------------------------------------------- thread management

RUNNERS = {
    "checkout": [lambda e: checkout(e)],
    "payments": [lambda e, i=i: payments(e, i) for i in (1, 2, 3)],
    "notifications": [lambda e: notifications(e)],
    "ledger": [lambda e: ledger(e)],
    "dashboard": [lambda e: dashboard(e)],
}


def start(svc: str) -> None:
    ev = threading.Event()
    S.stop[svc] = ev
    S.threads[svc] = []
    for fn in RUNNERS[svc]:
        t = threading.Thread(target=guarded, args=(svc, fn, ev), daemon=True, name=svc)
        t.start()
        S.threads[svc].append(t)


def guarded(svc: str, fn, ev: threading.Event) -> None:
    while not ev.is_set():
        try:
            fn(ev)
        except Exception as e:  # keep the service alive, as a supervisor would restart it
            count(svc, "crashes")
            log.exception("%s crashed: %s", svc, e)
            time.sleep(2)


def restart(svc: str) -> None:
    if svc in S.stop:
        S.stop[svc].set()
        for t in S.threads.get(svc, []):
            t.join(15)
    start(svc)


def extra(name: str, fn, *args) -> None:
    ev = threading.Event()
    S.stop[name] = ev
    t = threading.Thread(target=lambda: fn(ev, *args), daemon=True, name=name)
    t.start()
    S.threads[name] = [t]


def stop_extra(name: str) -> None:
    if name in S.stop:
        S.stop[name].set()
        for t in S.threads.get(name, []):
            t.join(10)
        S.stop.pop(name, None)


# ---------------------------------------------------------------------------- Connect

def put_sink(cfg: dict) -> dict:
    r = httpx.put(f"{CONNECT}/connectors/warehouse-sink/config", json=cfg, timeout=30)
    r.raise_for_status()
    return r.json()


def sink_status() -> dict:
    try:
        r = httpx.get(f"{CONNECT}/connectors/warehouse-sink/status", timeout=5)
        return r.json() if r.status_code == 200 else {}
    except httpx.HTTPError:
        return {}


def sink_past_express() -> dict:
    """Reset for sink-drops-plain-json: move the sink past the express service's plain-JSON
    records before it goes back to errors.tolerance=none. A sink task commits its offsets only
    every offset.flush.interval (60 s), so a restarted task re-reads the last minute of
    shipments; with plain JSON in it, a task without tolerance dies on every restart. The sink
    already wrote (or dropped) everything up to the end while it tolerated errors, so its new
    position is the end of each partition."""
    url = f"{CONNECT}/connectors/warehouse-sink"
    httpx.put(f"{url}/stop", timeout=30).raise_for_status()
    for _ in range(30):
        if sink_status().get("connector", {}).get("state") == "STOPPED":
            break
        time.sleep(1)
    c = Consumer(CONF | {"group.id": f"orders-reset-{uuid.uuid4().hex[:6]}"})
    parts = c.list_topics("shipments", timeout=10).topics["shipments"].partitions
    ends = {p: c.get_watermark_offsets(TopicPartition("shipments", p), timeout=10)[1] for p in parts}
    c.close()
    offsets = [{"partition": {"kafka_topic": "shipments", "kafka_partition": p}, "offset": {"kafka_offset": o}} for p, o in ends.items()]
    httpx.patch(f"{url}/offsets", json={"offsets": offsets}, timeout=30).raise_for_status()
    put_sink(SINK_CONFIG)
    httpx.put(f"{url}/resume", timeout=30).raise_for_status()
    return {"step": "warehouse-sink moved past the express shipments", "ok": True}


def warehouse_rows() -> int:
    try:
        with open(WAREHOUSE_FILE, "rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


# ---------------------------------------------------------------------------- faults

def apply(svc: str, body: dict) -> list[dict]:  # noqa: C901
    steps: list[dict] = []
    ch = S.chaos[svc]
    for k, v in body.items():
        if k in DEFAULTS[svc]:
            ch[k] = v
    if svc == "payments" and "provider_latency_ms" in body:
        steps.append({"step": f"provider latency {ch['provider_latency_ms']} ms", "ok": True})
    if svc == "checkout" and body.get("bulk_import"):
        spec = body["bulk_import"]
        extra("bulk-import", bulk_import, float(spec.get("seconds", 900)), float(spec.get("rate", 40)))
        steps.append({"step": "bulk import started", "ok": True})
    if svc == "notifications" and "renamed" in body:
        # The deploy: notifications is down for a while, then comes back with the cleaned-up config.
        stop_extra("notifications")
        S.stop.get("notifications", threading.Event()).set()
        down = float(body.get("down_s", 90))

        def comeback():
            time.sleep(down)
            restart("notifications")

        threading.Thread(target=comeback, daemon=True).start()
        steps.append({"step": f"notifications redeploying ({down:.0f} s)", "ok": True})
    if svc == "ledger" and body.get("hang"):
        hang_transaction()
        steps.append({"step": "reconciliation transaction left open", "ok": True})
    if svc == "warehouse-sink" and body.get("drop_plain_json"):
        put_sink(SINK_CONFIG | {"errors.tolerance": "all"})
        extra("express", express_shipments)
        steps.append({"step": "sink redeployed; express shipments started", "ok": True})
    if svc == "partner-api" and body.get("release"):
        java("partner-api", "PartnerApi")
        steps.append({"step": "partner-api released", "ok": True})
    if svc == "lab" and body.get("trial"):
        params = {k: v for k, v in body.items() if k != "trial"}
        trials.start(body["trial"], CONF, params)
        steps.append({"step": f"trial {body['trial']} started", "ok": True})
    if svc == "checkout" and "bad_schema_record" in body:
        steps.append(bad_schema_record())
    return steps


def bad_schema_record() -> dict:
    """incompatible-schema-record: a producer deploy registers its schema under the wrong
    subject (so the registry's compatibility rule for orders-value never sees it) and sends
    one record to orders."""
    sr = SchemaRegistryClient({"url": REGISTRY})
    ser = AvroSerializer(sr, ORDER_BAD, conf={"subject.name.strategy": lambda ctx, name: "orders-import-value"})
    p = Producer(CONF)
    oid = "o-" + uuid.uuid4().hex[:10]
    rec = {"order_id": oid, "tenant": "globex", "amount_cents": "1999", "placed_at": int(time.time() * 1000), "currency": "EUR"}
    p.produce("orders", key=oid, value=ser(rec, SerializationContext("orders", MessageField.VALUE)), headers=[("source", b"import")])
    p.flush(10)
    return {"step": "record with an incompatible schema sent", "ok": True}


def skip_bad_records() -> int:
    """Reset for incompatible-schema-record: move payments past records it cannot read."""
    sr = SchemaRegistryClient({"url": REGISTRY})
    de = AvroDeserializer(sr, ORDER_V1)
    admin = AdminClient(CONF)
    from confluent_kafka import ConsumerGroupTopicPartitions

    com = admin.list_consumer_group_offsets([ConsumerGroupTopicPartitions("payments")])["payments"].result(15)
    moved = 0
    c = Consumer(CONF | {"group.id": f"orders-reset-{uuid.uuid4().hex[:6]}", "enable.auto.commit": False})
    for tp in com.topic_partitions:
        if tp.offset < 0:
            continue
        c.assign([TopicPartition("orders", tp.partition, tp.offset)])
        m = c.poll(3)
        if m is None or m.error():
            continue
        try:
            de(m.value(), SerializationContext("orders", MessageField.VALUE))
        except Exception:
            moved += 1
            S.chaos["payments"].setdefault("_skip", []).append((tp.partition, m.offset()))
    c.close()
    return moved


def delete_group(group: str, background: bool = False) -> list[dict]:
    """Delete a consumer group a fault left behind (its committed offsets would make the next
    run of the fault resume from them). Retries while its last member is still leaving; a
    killed JVM's member stays until its session times out (45 s), so that case runs in the
    background."""
    if background:
        threading.Thread(target=_delete_group, args=(group,), kwargs={"tries": 45}, daemon=True).start()
        return [{"step": f"group {group} deleted once its last member times out", "ok": True}]
    return _delete_group(group)


def _delete_group(group: str, tries: int = 10) -> list[dict]:
    admin = AdminClient(CONF)
    for attempt in range(tries):
        try:
            admin.delete_consumer_groups([group])[group].result(10)
            return [{"step": f"group {group} deleted", "ok": True}]
        except Exception as e:
            if "GROUP_ID_NOT_FOUND" in str(e):
                return []
            if attempt == tries - 1 or "NON_EMPTY_GROUP" not in str(e):
                print(f"could not delete group {group}: {e}", flush=True)
                return [{"step": f"group {group} deleted", "ok": False, "error": str(e)[:200]}]
            time.sleep(2)
    return []


def reset(svc: str) -> list[dict]:  # noqa: C901
    steps: list[dict] = []
    rate = S.chaos[svc].get("rate")
    S.chaos[svc] = dict(DEFAULTS[svc])
    if rate is not None:
        S.chaos[svc]["rate"] = rate
    if svc == "checkout":
        stop_extra("bulk-import")
        try:
            n = skip_bad_records()
            if n:
                restart_payments_past_bad()
            steps.append({"step": "orders readable by payments", "ok": True, "skipped": n})
        except Exception as e:
            steps.append({"step": "orders readable by payments", "ok": False, "error": str(e)[:200]})
    if svc == "payments":
        steps.append({"step": "payments healthy", "ok": all(t.is_alive() for t in S.threads.get("payments", []))})
    if svc == "notifications":
        restart("notifications")
        steps.append({"step": "notifications on group notifications", "ok": True})
        # Forget the renamed deploy's group, so the next drill's renamed consumer starts at latest again.
        steps += delete_group("notifications-v2")
    if svc == "ledger":
        if S.hung is not None:
            try:
                S.hung.abort_transaction(30)
                steps.append({"step": "reconciliation transaction aborted", "ok": True})
            except KafkaException as e:
                steps.append({"step": "reconciliation transaction aborted", "ok": False, "error": str(e)[:200]})
            S.hung = None
    if svc == "warehouse-sink":
        express = "express" in S.stop
        stop_extra("express")
        try:
            if express or any(t.get("state") == "FAILED" for t in sink_status().get("tasks", [])):
                steps.append(sink_past_express())
            put_sink(SINK_CONFIG)
            st = {}
            for _ in range(20):
                st = sink_status()
                if st.get("connector", {}).get("state") == "RUNNING" and st.get("tasks") and all(t["state"] == "RUNNING" for t in st["tasks"]):
                    break
                if st.get("tasks") and any(t["state"] == "FAILED" for t in st["tasks"]):
                    httpx.post(f"{CONNECT}/connectors/warehouse-sink/restart?includeTasks=true&onlyFailed=true", timeout=10)
                time.sleep(1)
            steps.append({"step": "warehouse-sink running with errors.tolerance=none", "ok": st.get("connector", {}).get("state") == "RUNNING"})
        except httpx.HTTPError as e:
            steps.append({"step": "warehouse-sink config", "ok": False, "error": str(e)[:200]})
    if svc == "partner-api":
        stop_java("partner-api")
        steps.append({"step": "partner-api stopped", "ok": "partner-api" not in S.java})
        steps += delete_group("partner-api", background=True)  # else the next release relays a burst of stale updates
    if svc == "fulfilment":
        java("fulfilment", "Fulfilment")
        steps.append({"step": "fulfilment running", "ok": S.java["fulfilment"].poll() is None})
    if svc == "lab":
        steps += trials.stop_all()
    if svc == "dashboard":
        steps.append({"step": "dashboard healthy", "ok": all(t.is_alive() for t in S.threads.get("dashboard", []))})
    return steps


def restart_payments_past_bad() -> None:
    """Commit past the unreadable records for the payments group (members restart)."""
    S.stop["payments"].set()
    for t in S.threads.get("payments", []):
        t.join(20)
    from confluent_kafka import ConsumerGroupTopicPartitions

    admin = AdminClient(CONF)
    tps = [TopicPartition("orders", p, o + 1) for p, o in S.chaos["payments"].pop("_skip", [])]
    if tps:
        for _ in range(10):
            try:
                admin.alter_consumer_group_offsets([ConsumerGroupTopicPartitions("payments", tps)])["payments"].result(15)
                break
            except KafkaException:
                time.sleep(2)  # the group needs to be empty first
    start("payments")


# ---------------------------------------------------------------------------- HTTP

app = FastAPI(title="order platform")


def stats(svc: str) -> dict:
    out: dict[str, Any] = {"service": svc, "settings": {k: v for k, v in S.chaos[svc].items() if not k.startswith("_")}, "counts": dict(S.counts[svc])}
    active = {k: v for k, v in S.chaos[svc].items() if not k.startswith("_") and k != "rate" and v != DEFAULTS[svc].get(k)}
    if svc == "checkout":
        active |= {"bulk_import": True} if "bulk-import" in S.stop and not S.stop["bulk-import"].is_set() else {}
    if svc == "ledger" and S.hung is not None:
        active["hang"] = True
    if svc == "warehouse-sink":
        out["warehouse_rows"] = warehouse_rows()
        st = sink_status()
        out["connector"] = st.get("connector", {}).get("state")
    if svc == "lab":
        out |= trials.stats()
        active = {"trial": True} if trials.CURRENT else {}
    if svc in ("fulfilment", "partner-api"):
        out["running"] = svc in S.java and S.java[svc].poll() is None
    out["active"] = bool(active)
    return out


def known(svc: str) -> str:
    if svc not in SERVICES:
        raise HTTPException(404, f"no service {svc}")
    return svc


@app.get("/svc/{svc}/_stats")
def get_stats(svc: str) -> dict:
    return stats(known(svc))


@app.post("/svc/{svc}/_chaos")
def chaos(svc: str, body: dict) -> dict:
    known(svc)
    steps = reset(svc) if body.get("reset") else apply(svc, body)
    out = stats(svc)
    out["steps"] = steps
    out["ok"] = all(s.get("ok") for s in steps)
    return out


@app.post("/svc/{svc}/_load")
def load(svc: str, body: dict) -> dict:
    if svc != "checkout":
        raise HTTPException(400, "only checkout generates load")
    S.chaos["checkout"]["rate"] = max(0.0, min(float(body.get("rps", DEFAULTS["checkout"]["rate"])), 20.0))
    return stats("checkout")


@app.get("/metrics", response_class=PlainTextResponse)
def metrics() -> str:
    out = ["# HELP orders_events_total Application events per service.", "# TYPE orders_events_total counter"]
    with S.lock:
        for svc, c in S.counts.items():
            for k, n in sorted(c.items()):
                out.append(f'orders_events_total{{service="{svc}",event="{k}"}} {n}')
    out += ["# HELP orders_provider_latency_ms The payment provider's configured latency.", "# TYPE orders_provider_latency_ms gauge",
            f"orders_provider_latency_ms {S.chaos['payments']['provider_latency_ms']}",
            "# HELP orders_dashboard_revenue_cents Revenue the dashboard has read (read_committed).", "# TYPE orders_dashboard_revenue_cents gauge",
            f"orders_dashboard_revenue_cents {S.revenue_cents}",
            "# HELP orders_dashboard_last_update_seconds When the dashboard last read a ledger entry (Unix time).", "# TYPE orders_dashboard_last_update_seconds gauge",
            f"orders_dashboard_last_update_seconds {S.dashboard_updated:.0f}",
            "# HELP orders_warehouse_rows Rows in the warehouse (lines the sink wrote).", "# TYPE orders_warehouse_rows gauge",
            f"orders_warehouse_rows {warehouse_rows()}",
            "# HELP orders_checkout_rate Orders checkout places per second.", "# TYPE orders_checkout_rate gauge",
            f"orders_checkout_rate {S.chaos['checkout']['rate']}"]
    out += trials.metrics()
    return "\n".join(out) + "\n"


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": S.ready, "setup_error": S.setup_error}


def boot() -> None:
    try:
        setup()
        for svc in RUNNERS:
            start(svc)
        java("fulfilment", "Fulfilment")
        for _ in range(60):
            try:
                put_sink(SINK_CONFIG)
                break
            except httpx.HTTPError:
                time.sleep(2)
        S.ready = True
        log.info("order platform up")
    except Exception as e:
        S.setup_error = str(e)
        log.exception("setup failed")


@app.on_event("startup")
def on_start() -> None:
    threading.Thread(target=boot, daemon=True).start()


@app.on_event("shutdown")
def on_stop() -> None:
    for name in list(S.java):
        stop_java(name)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8090")), log_level="warning")
