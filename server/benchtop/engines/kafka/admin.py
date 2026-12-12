"""What the engine does to the lab cluster, as User:admin.

Every librdkafka call runs in a small pool of worker processes, never in the API
process: librdkafka 2.16 can abort the whole process on an internal assertion when a
broker goes away mid-request (experiments kill brokers on purpose), and a dead worker
only costs a retry. ``Ops`` holds the synchronous work; each worker builds one and
keeps its admin client. ``KafkaAdmin`` is the async face the engine uses.
"""

from __future__ import annotations

import asyncio
import json
import logging
import multiprocessing
import os
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from typing import Any

from confluent_kafka import Consumer, ConsumerGroupTopicPartitions, IsolationLevel, KafkaException, TopicPartition, TopicCollection
from confluent_kafka.admin import (
    AclBinding,
    AclBindingFilter,
    AclOperation,
    AclPermissionType,
    AdminClient,
    ConfigResource,
    NewPartitions,
    NewTopic,
    OffsetSpec,
    ResourcePatternType,
    ResourceType,
    ScramCredentialInfo,
    ScramMechanism,
    UserScramCredentialDeletion,
    UserScramCredentialUpsertion,
)

log = logging.getLogger("benchtop.kafka.admin")

PREFIXED_RESOURCES = (ResourceType.TOPIC, ResourceType.GROUP, ResourceType.TRANSACTIONAL_ID)


async def blocking(fn, *a, **kw):
    """A plain blocking call in a thread (no librdkafka objects inside)."""
    return await asyncio.to_thread(fn, *a, **kw)


def sasl(bootstrap: str, user: str, password: str, protocol: str = "SASL_PLAINTEXT") -> dict:
    return {"bootstrap.servers": bootstrap, "security.protocol": protocol, "sasl.mechanism": "SCRAM-SHA-512",
            "sasl.username": user, "sasl.password": password}


class Ops:
    """The synchronous work, run inside a worker process."""

    def __init__(self, conf: dict):
        self.conf = conf
        self._admin: AdminClient | None = None

    @property
    def admin(self) -> AdminClient:
        if self._admin is None:
            self._admin = AdminClient(self.conf | {"socket.timeout.ms": 10000})
        return self._admin

    # ---------------------------------------------------------------- users and ACLs
    def _create_user(self, user: str, password: str, prefixes: list[str], idempotent: bool = True) -> None:
        a = self.admin
        cred = UserScramCredentialUpsertion(user, ScramCredentialInfo(ScramMechanism.SCRAM_SHA_512, 8192), password.encode())
        a.alter_user_scram_credentials([cred])[user].result(15)
        binds = [AclBinding(rt, p, ResourcePatternType.PREFIXED, f"User:{user}", "*", AclOperation.ALL, AclPermissionType.ALLOW)
                 for p in prefixes for rt in PREFIXED_RESOURCES]
        if idempotent:  # transactional producers need it with Kafka < 3.0 brokers; harmless here
            binds.append(AclBinding(ResourceType.BROKER, "kafka-cluster", ResourcePatternType.LITERAL, f"User:{user}", "*",
                                    AclOperation.IDEMPOTENT_WRITE, AclPermissionType.ALLOW))
        binds.append(AclBinding(ResourceType.BROKER, "kafka-cluster", ResourcePatternType.LITERAL, f"User:{user}", "*",
                                AclOperation.DESCRIBE, AclPermissionType.ALLOW))
        for f in a.create_acls(binds).values():
            f.result(15)


    def _delete_user(self, user: str) -> None:
        a = self.admin
        flt = AclBindingFilter(ResourceType.ANY, None, ResourcePatternType.ANY, f"User:{user}", None, AclOperation.ANY, AclPermissionType.ANY)
        try:
            a.delete_acls([flt])[flt].result(15)
        except Exception as e:
            log.warning("delete acls of %s: %s", user, e)
        try:
            a.alter_user_scram_credentials([UserScramCredentialDeletion(user, ScramMechanism.SCRAM_SHA_512)])[user].result(15)
        except Exception as e:
            if "RESOURCE_NOT_FOUND" not in str(e):
                log.warning("delete scram user %s: %s", user, e)


    def _users(self) -> list[str]:
        try:
            res = self.admin.describe_user_scram_credentials().result(15)
        except Exception:
            return []
        return list(res)


    # ---------------------------------------------------------------- topics
    def _create_topic(self, name: str, partitions: int = 1, rf: int = 3, config: dict | None = None) -> None:
        f = self.admin.create_topics([NewTopic(name, partitions, rf, config={k: str(v) for k, v in (config or {}).items()})], operation_timeout=15)
        try:
            f[name].result(20)
        except KafkaException as e:
            if "TOPIC_ALREADY_EXISTS" not in str(e):
                raise


    def _add_partitions(self, name: str, total: int) -> None:
        self.admin.create_partitions([NewPartitions(name, total)])[name].result(20)

    def _topics(self, prefix: str = "") -> dict[str, dict]:
        md = self.admin.list_topics(timeout=10)
        out = {}
        for name, t in md.topics.items():
            if not name.startswith(prefix):
                continue
            out[name] = {"partitions": {p: {"leader": pm.leader, "replicas": list(pm.replicas), "isr": list(pm.isrs)} for p, pm in t.partitions.items()},
                         "error": str(t.error) if t.error else None}
        return out


    def _delete_topics(self, names: list[str]) -> None:
        if not names:
            return
        for n, f in self.admin.delete_topics(names, operation_timeout=15).items():
            try:
                f.result(20)
            except Exception as e:
                if "UNKNOWN_TOPIC" not in str(e):
                    log.warning("delete topic %s: %s", n, e)


    def _topic_config(self, name: str) -> dict[str, str]:
        res = ConfigResource(ConfigResource.Type.TOPIC, name)
        cfg = self.admin.describe_configs([res])[res].result(15)
        return {k: v.value for k, v in cfg.items()}

    def _topic_config_sources(self, name: str) -> dict[str, str]:
        """Where each value comes from: DYNAMIC_TOPIC_CONFIG when set on the topic itself."""
        res = ConfigResource(ConfigResource.Type.TOPIC, name)
        cfg = self.admin.describe_configs([res])[res].result(15)
        from confluent_kafka.admin import ConfigSource

        return {k: ConfigSource(v.source).name if isinstance(v.source, int) else v.source.name for k, v in cfg.items()}


    def _describe_topic(self, name: str) -> dict:
        d = self.admin.describe_topics(TopicCollection([name]))[name].result(15)
        return {"partitions": len(d.partitions), "replication_factor": len(d.partitions[0].replicas) if d.partitions else 0,
                "isr": {p.id: [n.id for n in p.isr] for p in d.partitions}, "leaders": {p.id: (p.leader.id if p.leader else None) for p in d.partitions}}

    # ---------------------------------------------------------------- offsets
    def _offsets(self, topic: str, spec: str = "latest", at_ms: int | None = None, committed: bool = False) -> dict[int, int]:
        """Per partition: ``latest`` (high watermark), ``earliest`` (log start), ``time``;
        ``committed=True`` asks with read_committed, so ``latest`` is the last stable offset."""
        # Not list_topics(topic): a named metadata request may auto-create the topic, and the
        # client then keeps refreshing it, so a deleted topic would come back. A full request never creates.
        md = self.admin.list_topics(timeout=10)
        parts = list(md.topics[topic].partitions) if topic in md.topics else []
        if not parts:
            return {}
        os_ = {"earliest": OffsetSpec.earliest(), "latest": OffsetSpec.latest(), "max_timestamp": OffsetSpec.max_timestamp()}.get(spec)
        if spec == "time":
            os_ = OffsetSpec.for_timestamp(int(at_ms or 0))
        req = {TopicPartition(topic, p): os_ for p in parts}
        iso = IsolationLevel.READ_COMMITTED if committed else IsolationLevel.READ_UNCOMMITTED
        res = self.admin.list_offsets(req, isolation_level=iso, request_timeout=15)
        return {tp.partition: f.result(15).offset for tp, f in res.items()}


    # ---------------------------------------------------------------- groups
    def _groups(self, prefix: str = "") -> list[dict]:
        res = self.admin.list_consumer_groups(request_timeout=10).result(15)
        return [{"group": g.group_id, "state": str(g.state).split(".")[-1], "type": str(getattr(g, "type", "")).split(".")[-1]}
                for g in res.valid if g.group_id.startswith(prefix)]


    def _describe_group(self, group: str) -> dict:
        d = self.admin.describe_consumer_groups([group], request_timeout=10)[group].result(15)
        members = [{"id": m.member_id, "client_id": m.client_id, "host": m.host, "instance": m.group_instance_id,
                    "assignment": sorted((tp.topic, tp.partition) for tp in (m.assignment.topic_partitions if m.assignment else []))}
                   for m in d.members]
        return {"group": group, "state": str(d.state).split(".")[-1], "type": str(getattr(d, "type", "")).split(".")[-1],
                "assignor": d.partition_assignor, "members": members}


    def _committed(self, group: str) -> dict[tuple[str, int], int]:
        f = self.admin.list_consumer_group_offsets([ConsumerGroupTopicPartitions(group)], request_timeout=10)[group]
        r = f.result(15)
        return {(tp.topic, tp.partition): tp.offset for tp in r.topic_partitions if tp.offset >= 0}


    def _delete_groups(self, names: list[str]) -> None:
        if not names:
            return
        for n, f in self.admin.delete_consumer_groups(names, request_timeout=10).items():
            try:
                f.result(15)
            except Exception as e:
                if "GROUP_ID_NOT_FOUND" not in str(e) and "NON_EMPTY" not in str(e):
                    log.debug("delete group %s: %s", n, e)

    # ---------------------------------------------------------------- reading records
    def _read(self, topic: str, committed: bool = False, limit: int = 20000, timeout_s: float = 8) -> list[dict]:
        """Every record of a topic, oldest first per partition, as the admin sees it."""
        ends = self._offsets(topic, "latest", committed=committed)
        starts = self._offsets(topic, "earliest")
        want = {p: e for p, e in ends.items() if e > starts.get(p, 0)}
        if not want:
            return []
        c = Consumer(self.conf | {"group.id": f"benchtop-reader-{time.time_ns()}", "enable.auto.commit": False, "enable.partition.eof": True,
                                  "isolation.level": "read_committed" if committed else "read_uncommitted", "fetch.wait.max.ms": 50})
        try:
            c.assign([TopicPartition(topic, p, starts.get(p, 0)) for p in want])
            out: list[dict] = []
            done: set[int] = set()
            deadline = time.time() + timeout_s
            while len(done) < len(want) and time.time() < deadline and len(out) < limit:
                for m in c.consume(500, timeout=0.5):
                    if m.error():
                        if m.error().code() == -191:  # _PARTITION_EOF
                            done.add(m.partition())
                        continue
                    out.append({"partition": m.partition(), "offset": m.offset(), "key": m.key(), "value": m.value(),
                                "headers": [(k, v) for k, v in (m.headers() or [])], "timestamp": m.timestamp()[1], "timestamp_type": m.timestamp()[0]})
                    if m.offset() + 1 >= want[m.partition()]:
                        done.add(m.partition())
            return out
        finally:
            c.close()


    def _produce(self, topic: str, records: list[dict], conf: dict | None = None) -> int:
        from confluent_kafka import Producer

        p = Producer(self.conf | {"linger.ms": 5, "enable.idempotence": True} | (conf or {}))
        errors: list = []
        for r in records:
            while True:
                try:
                    p.produce(topic, key=r.get("key"), value=r.get("value"), partition=r.get("partition", -1),
                              headers=r.get("headers"), timestamp=r.get("timestamp", 0),
                              on_delivery=lambda e, m: errors.append(e) if e else None)
                    break
                except BufferError:
                    p.poll(0.1)
        p.flush(30)
        if errors:
            raise RuntimeError(f"seeding {topic}: {errors[0]}")
        return len(records)


    def _ping(self) -> str:
        md = self.admin.list_topics(timeout=3)
        return f"{len(md.brokers)} brokers, cluster {md.cluster_id}"

    def _alter_topic_config(self, name: str, set_: dict | None = None, delete: list | None = None) -> None:
        from confluent_kafka.admin import AlterConfigOpType, ConfigEntry

        entries = [ConfigEntry(k, str(v), incremental_operation=AlterConfigOpType.SET) for k, v in (set_ or {}).items()]
        entries += [ConfigEntry(k, "", incremental_operation=AlterConfigOpType.DELETE) for k in delete or []]
        res = ConfigResource(ResourceType.TOPIC, name, incremental_configs=entries)
        for f in self.admin.incremental_alter_configs([res]).values():
            f.result(15)

    def _alter_offsets(self, group: str, offsets: list[tuple[str, int, int]]) -> None:
        tps = [TopicPartition(t, p, o) for t, p, o in offsets]
        self.admin.alter_consumer_group_offsets([ConsumerGroupTopicPartitions(group, tps)])[group].result(15)

    def _txn_produce(self, txn_id: str, topic: str, records: list[dict], outcome: str) -> None:
        from confluent_kafka import Producer

        p = Producer(self.conf | {"transactional.id": txn_id, "transaction.timeout.ms": 600000})
        p.init_transactions(20)
        p.begin_transaction()
        for r in records:
            p.produce(topic, key=r.get("key"), value=r.get("value"), headers=r.get("headers"))
        p.flush(20)
        if outcome == "commit":
            p.commit_transaction(20)
        else:
            p.abort_transaction(20)

    def _access(self, conf: dict, topic: str, op: str, group: str) -> str | None:
        """Try one write or read with another principal's credentials: None if allowed,
        else the error's name."""
        from confluent_kafka import Producer

        if op == "write":
            errs: list = []
            p = Producer(conf | {"message.timeout.ms": 5000})
            p.produce(topic, b"lab-check", on_delivery=lambda e, m: errs.append(e))
            p.flush(8)
            if not errs:
                return "timeout"
            return None if errs[0] is None else errs[0].name()
        cons = Consumer(conf | {"group.id": group})
        try:
            cons.assign([TopicPartition(topic, 0, 0)])
            m = cons.poll(5)
            return m.error().name() if m is not None and m.error() else None
        except KafkaException as e:
            return e.args[0].name()
        finally:
            cons.close()


# ---------------------------------------------------------------- the worker pool

_OPS: Ops | None = None


def _init(conf: dict) -> None:
    global _OPS
    import signal

    signal.signal(signal.SIGINT, signal.SIG_IGN)
    # Exit with the API: an orphaned worker keeps its admin client, which keeps refreshing
    # metadata for every topic it ever touched (and can bring deleted ones back).
    parent = os.getppid()

    def watch() -> None:
        while os.getppid() == parent:
            time.sleep(2)
        os._exit(0)

    threading.Thread(target=watch, daemon=True).start()
    _OPS = Ops(conf)


def _run(name: str, args: tuple, kwargs: dict):
    try:
        return getattr(_OPS, "_" + name)(*args, **kwargs)
    except Exception as e:  # librdkafka errors don't always pickle; keep the text
        raise RuntimeError(f"{type(e).__name__}: {e}") from None


class KafkaAdmin:
    """Async calls into the worker pool. A worker that dies (librdkafka abort) breaks the
    pool; it is rebuilt and the call is tried once more."""

    def __init__(self, bootstrap: str, user: str, password: str, workers: int | None = None):
        self.conf = sasl(bootstrap, user, password)
        self.workers = workers or int(os.getenv("BENCHTOP_KAFKA_WORKERS", "6"))
        self._pool: ProcessPoolExecutor | None = None

    def pool(self) -> ProcessPoolExecutor:
        if self._pool is None:
            self._pool = ProcessPoolExecutor(self.workers, mp_context=multiprocessing.get_context("spawn"), initializer=_init, initargs=(self.conf,))
        return self._pool

    async def call(self, name: str, *args, **kwargs):
        loop = asyncio.get_running_loop()
        for attempt in (1, 2):
            pool = self.pool()
            try:
                return await loop.run_in_executor(pool, _run, name, args, kwargs)
            except BrokenProcessPool:
                log.warning("a Kafka worker process died during %s; restarting the pool", name)
                if self._pool is pool:
                    self._pool = None
                    pool.shutdown(wait=False, cancel_futures=True)
                if attempt == 2:
                    raise RuntimeError(f"the Kafka worker died twice during {name}") from None

    def close(self) -> None:
        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)

    def __getattr__(self, name: str):
        if name.startswith("_") or not hasattr(Ops, "_" + name):
            raise AttributeError(name)
        return lambda *a, **kw: self.call(name, *a, **kw)


def decode(b: bytes | None) -> Any:
    """A record key or value as the checks see it: JSON if it parses, else text, else bytes."""
    if b is None:
        return None
    try:
        t = b.decode()
    except UnicodeDecodeError:
        return b
    try:
        return json.loads(t)
    except ValueError:
        return t
