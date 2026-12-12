"""Run lifecycle for the Kafka engine: set up, describe, observe, purge.

``setup`` creates the run's SCRAM user and prefixed ACLs, then the lesson's
``kafka:`` block: topics (partitions, replication, configs), records seeded into
them (templated, from a file, inside a transaction that commits, aborts or stays
open), consumer groups with committed offsets, files for Connect, and an optional
engine-side hook (``_setup.py`` in the lesson folder) for anything else.

``env`` is what the program sees; ``files`` adds the shipped helpers: ``kafkalab.py``
(Python), ``client.properties`` (Java and the CLI) and ``ca.pem`` (the lab CA).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
import secrets
import shutil
import time
from pathlib import Path
from typing import Any

import httpx

from ...plugins import Lesson
from . import holder
from .admin import KafkaAdmin, blocking, sasl
from .console import _admin_props
from .store import Run, Store

log = logging.getLogger("benchtop.kafka.runs")

RUN_NAME = re.compile(r"^run-([0-9a-f]{10})(?:$|[.-])")  # a run's user, topics and connectors
HERE = Path(__file__).resolve().parent


def render(template: Any, **names) -> Any:
    """Seed templates: strings are Python f-strings over ``i``, ``n``, ``rng``, ``run``, ``now_ms``
    (lesson content is trusted course material), dicts and lists recursively."""
    if isinstance(template, str):
        if "{" not in template:
            return template
        return eval(compile("f" + repr(template), "<seed>", "eval"), {"__builtins__": {"str": str, "int": int, "len": len, "abs": abs, "min": min, "max": max, "round": round, "hex": hex}}, names)  # noqa: S307
    if isinstance(template, dict):
        return {k: render(v, **names) for k, v in template.items()}
    if isinstance(template, list):
        return [render(v, **names) for v in template]
    return template


def _typed(v: Any) -> Any:
    """``"{i}"`` renders to a string; seeds want numbers where the text is one."""
    if isinstance(v, str) and re.fullmatch(r"-?\d+", v):
        return int(v)
    if isinstance(v, dict):
        return {k: _typed(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_typed(x) for x in v]
    return v


def encode(v: Any) -> bytes | None:
    if v is None:
        return None
    if isinstance(v, bytes):
        return v
    if isinstance(v, (dict, list)):
        return json.dumps(v, separators=(",", ":")).encode()
    return str(v).encode()


class Lifecycle:
    def __init__(self, admin: KafkaAdmin, store: Store, s, http: httpx.AsyncClient):
        self.admin = admin
        self.store = store
        self.s = s
        self.http = http

    # ---------------------------------------------------------------- set-up
    def seed_records(self, spec: dict, run: Run, lesson: Lesson) -> list[dict]:
        rng = random.Random(f"{run.id}:{spec.get('name')}")
        out: list[dict] = []
        if spec.get("file"):
            f = lesson.files.get(spec["file"])
            for line in (f or {}).get("content", "").splitlines():
                if line.strip():
                    r = json.loads(line)
                    out.append(r)
        n = int(spec.get("count", 0))
        now_ms = int(time.time() * 1000)
        for i in range(n):
            names = {"i": i, "n": n, "rng": rng, "run": run.id, "now_ms": now_ms}
            rec = {"key": render(spec.get("key"), **names), "value": _typed(render(spec.get("value", "{i}"), **names))}
            if "headers" in spec:
                rec["headers"] = [(k, str(render(v, **names)).encode()) for k, v in spec["headers"].items()]
            if "partition" in spec:
                rec["partition"] = int(render(spec["partition"], **names))
            if "timestamp" in spec:
                rec["timestamp"] = int(render(spec["timestamp"], **names))
            out.append(rec)
        for r in out:
            r["key"] = encode(r.get("key"))
            if spec.get("format") != "registry":  # registry values are framed in setup, once the schema has an id
                r["value"] = encode(r.get("value"))
        return out

    async def registry_frame(self, run: Run, topic: str, seed: dict, lesson: Lesson, recs: list[dict]) -> list[dict]:
        """``format: registry``: register the seed's Avro schema under ``<topic>-value`` and
        write each value in the Confluent wire format (magic 0, schema id, Avro body)."""
        import io
        import struct

        import fastavro

        f = lesson.files.get(seed.get("schema", ""))
        if not f or not self.s.registry_url:
            raise RuntimeError(f"seed of {topic}: format registry needs `schema:` naming a support file, and a registry")
        text = f["content"]
        r = await self.http.post(f"{self.s.registry_url}/subjects/{run.topic(topic)}-value/versions",
                                 json={"schema": text}, headers={"content-type": "application/vnd.schemaregistry.v1+json"}, timeout=10)
        r.raise_for_status()
        sid = r.json()["id"]
        parsed = fastavro.parse_schema(json.loads(text))
        for rec in recs:
            v = rec.get("value")
            if isinstance(v, (str, bytes)):
                v = json.loads(v)
            buf = io.BytesIO()
            buf.write(struct.pack(">bI", 0, sid))
            fastavro.schemaless_writer(buf, parsed, v)
            rec["value"] = buf.getvalue()
        return recs

    async def setup(self, run: Run, lesson: Lesson) -> None:
        spec = lesson.meta.get("kafka") or {}
        run.password = secrets.token_urlsafe(18)
        await self.admin.create_user(run.user, run.password, [run.prefix])
        for t in spec.get("topics", []):
            name = run.topic(t["name"])
            run.topics[t["name"]] = name
            if t.get("create", True):
                await self.admin.create_topic(name, int(t.get("partitions", 1)), int(t.get("replication", 3)), t.get("config"))
        for g in spec.get("groups", []):
            gname = g["name"] if isinstance(g, dict) else g
            run.groups[gname] = run.group(gname)
        # Records last: the topics exist on every broker by now.
        for t in spec.get("topics", []):
            for seed in ([t["seed"]] if isinstance(t.get("seed"), dict) else t.get("seed") or []):
                recs = self.seed_records(seed | {"name": t["name"]}, run, lesson)
                if not recs:
                    continue
                if seed.get("format") == "registry":
                    recs = await self.registry_frame(run, t["name"], seed, lesson, recs)
                txn = seed.get("transaction")  # commit | abort | open
                if txn:
                    await self.txn_produce(run, t["name"], recs, txn)
                else:
                    await self.admin.produce(run.topic(t["name"]), recs)
        for g in spec.get("groups", []):
            if isinstance(g, dict) and g.get("commit"):
                await self.commit(run, g["name"], g["commit"])
        if spec.get("files"):
            d = self.run_dir(run)
            for name, text in spec["files"].items():
                (d / name).write_text(render(text, run=run.id, i=0, n=0, rng=random.Random(run.id), now_ms=0) if "{" in text and spec.get("template_files") else text)
        hook = lesson.files.get("_setup.py")
        if hook:
            ns: dict = {}
            exec(compile(hook["content"], f"{lesson.id}/_setup.py", "exec"), ns)  # noqa: S102 - trusted course content
            if "setup" in ns:
                await ns["setup"](run, self, lesson)

    async def txn_produce(self, run: Run, topic: str, recs: list[dict], outcome: str) -> None:
        """Write records in one transaction that commits, aborts, or stays open (``open``:
        a holder process keeps the transaction hanging until the run is purged)."""
        txn_id = f"{run.prefix}seed-{topic}-{outcome}"
        if outcome != "open":
            await self.admin.txn_produce(txn_id, run.topic(topic), recs, outcome)
            return
        proc = await holder.start(self.admin.conf, {"mode": "txn-open", "txn_id": txn_id, "topic": run.topic(topic), "records": recs})
        run.seeded.setdefault("_procs", []).append(proc)

    async def commit(self, run: Run, group: str, spec: dict) -> None:
        """Commit offsets for a group before the run: ``{topic: end | start | N | {partition: N}}``."""
        tps = []
        for topic, where in spec.items():
            name = run.topic(topic)
            ends = await self.admin.offsets(name, "latest")
            for p, end in ends.items():
                off = end if where == "end" else 0 if where == "start" else (where.get(p, where.get(str(p), 0)) if isinstance(where, dict) else int(where))
                tps.append((name, p, int(off)))
        await self.admin.alter_offsets(run.group(group), tps)

    # ---------------------------------------------------------------- what the program sees
    def run_dir(self, run: Run) -> Path:
        d = Path(self.s.connect_files) / run.user
        d.mkdir(parents=True, exist_ok=True)
        # Connect writes here under its own UID (another pod on Kubernetes).
        try:
            d.chmod(0o777)
        except OSError:
            pass
        return d

    def env(self, run: Run, lesson: Lesson) -> dict[str, str]:
        spec = lesson.meta.get("kafka") or {}
        e = {
            "KAFKA_BOOTSTRAP": self.s.runner_bootstrap,
            "KAFKA_SECURITY_PROTOCOL": "SASL_PLAINTEXT",
            "KAFKA_SASL_MECHANISM": "SCRAM-SHA-512",
            "KAFKA_USERNAME": run.user,
            "KAFKA_PASSWORD": run.password,
            "KAFKA_PREFIX": run.prefix,
            "RUN_ID": run.id,
            # librdkafka starts a thread per broker; glibc gives each its own 64 MB malloc arena,
            # which under the runner's address-space limit fails with "Unable to create broker thread"
            "MALLOC_ARENA_MAX": "2",
        }
        for name, real in run.topics.items():
            e["TOPIC_" + re.sub(r"\W", "_", name).upper()] = real
        if len(run.topics) == 1 or "topic" in spec:
            e["TOPIC"] = run.topic(spec.get("topic") or next(iter(run.topics), None))
        for name, real in run.groups.items():
            e["GROUP_" + re.sub(r"\W", "_", name).upper()] = real
        if run.groups:
            e["GROUP"] = next(iter(run.groups.values()))
        if spec.get("tls"):
            e["KAFKA_SSL_BOOTSTRAP"] = self.s.runner_ssl_bootstrap
        if spec.get("registry"):
            e["SCHEMA_REGISTRY_URL"] = self.s.runner_registry_url
        e["KAFKALAB_SINK_URL"] = f"{self.s.runner_api}/api/kafka/sink/{run.token}"
        for k, v in (spec.get("env") or {}).items():
            e[k] = str(render(v, run=run.id, i=0, n=0, rng=random.Random(run.id), now_ms=int(time.time() * 1000)) if isinstance(v, str) else v)
        return e

    def files(self, run: Run, lesson: Lesson) -> dict[str, str]:
        out = {name: f["content"] for name, f in lesson.files.items() if name not in ("starter", "solution") and f.get("content") is not None and f.get("ship", True)}
        out["kafkalab.py"] = (HERE / "kafkalab.py").read_text()
        out["bin/kafka-transactions.sh"] = (HERE / "kafka-transactions.sh").read_text()  # abort goes through the lab
        out["client.properties"] = "\n".join([
            f"bootstrap.servers={self.s.runner_bootstrap}",
            "security.protocol=SASL_PLAINTEXT",
            "sasl.mechanism=SCRAM-SHA-512",
            f'sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required username="{run.user}" password="{run.password}";',
            "",
        ])
        ca = Path(self.s.ca_file)
        if ca.exists():
            out["ca.pem"] = ca.read_text()
        return out

    # ---------------------------------------------------------------- snapshot (for the UI)
    async def snapshot(self, run: Run) -> dict:
        topics = await self.admin.topics(run.prefix)
        view: dict[str, Any] = {"topics": [], "groups": []}
        for name in sorted(topics):
            try:
                start, end = await self.admin.offsets(name, "earliest"), await self.admin.offsets(name, "latest")
                lso = await self.admin.offsets(name, "latest", committed=True)
            except Exception:
                start, end, lso = {}, {}, {}
            view["topics"].append({"name": run.short(name), "partitions": [
                {"partition": p, "start": start.get(p), "end": end.get(p), "lso": lso.get(p), "leader": info["leader"], "isr": info["isr"]}
                for p, info in sorted(topics[name]["partitions"].items())]})
        for g in await self.admin.groups(run.prefix):
            try:
                committed = await self.admin.committed(g["group"])
            except Exception:
                committed = {}
            view["groups"].append({"name": run.short(g["group"]), "state": g["state"], "type": g["type"],
                                   "committed": [{"topic": run.short(t), "partition": p, "offset": o} for (t, p), o in sorted(committed.items())]})
        return view

    async def set_quota(self, run: Run, q: dict | None) -> None:
        base = [f"{self.s.kafka_home}/bin/kafka-configs.sh", "--bootstrap-server", self.s.bootstrap,
                "--command-config", _admin_props(self.s), "--entity-type", "users", "--entity-name", run.user, "--alter"]
        names = ("producer_byte_rate", "consumer_byte_rate", "request_percentage")
        if q:
            keys = [k for k in q if k in names]
            args = ["--add-config", ",".join(f"{k}={q[k]}" for k in keys)]
            run.seeded["_quota"] = sorted(set(run.seeded.get("_quota", [])) | set(keys))
        else:
            keys = run.seeded.pop("_quota", None)
            if not keys:
                return
            args = ["--delete-config", ",".join(keys)]
        proc = await asyncio.create_subprocess_exec(*base, *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                                                    env=os.environ | {"KAFKA_HEAP_OPTS": "-Xmx128m"})
        out, _ = await asyncio.wait_for(proc.communicate(), 60)
        os.unlink(base[4])
        if proc.returncode != 0:
            raise RuntimeError(out.decode(errors="replace").strip().splitlines()[-1][:200])

    # ---------------------------------------------------------------- clean-up
    async def purge_run(self, run_id: str, run: Run | None = None) -> None:
        prefix = f"run-{run_id}."
        if run:
            for proc in run.seeded.pop("_procs", []):
                holder.stop(proc)
            if run.seeded.get("_quota"):
                try:
                    await self.set_quota(run, None)
                except Exception as e:
                    log.warning("could not lift the quota of %s: %s", run.user, e)
        if self.s.connect_url:  # by prefix, so a run this API forgot loses its connectors too
            try:
                r = await self.http.get(f"{self.s.connect_url}/connectors", timeout=5)
                names = set(r.json() if r.status_code == 200 else []) | set(run.connectors if run else [])
                for name in sorted(n for n in names if n.startswith(prefix)):
                    await self.http.delete(f"{self.s.connect_url}/connectors/{name}", timeout=10)
            except (httpx.HTTPError, ValueError):
                pass
        try:
            await self.admin.delete_topics(list(await self.admin.topics(prefix)))
            await self.admin.delete_groups([g["group"] for g in await self.admin.groups(prefix)])
        except Exception as e:
            log.warning("purge %s: %s", run_id, e)
        await self.admin.delete_user(f"run-{run_id}")
        if self.s.registry_url:
            try:
                r = await self.http.get(f"{self.s.registry_url}/subjects", timeout=5)
                for subj in r.json() if r.status_code == 200 else []:
                    if subj.startswith(prefix):
                        await self.http.delete(f"{self.s.registry_url}/subjects/{subj}", timeout=5)
                        await self.http.delete(f"{self.s.registry_url}/subjects/{subj}?permanent=true", timeout=5)
            except (httpx.HTTPError, ValueError):
                pass
        shutil.rmtree(Path(self.s.connect_files) / f"run-{run_id}", ignore_errors=True)

    async def sweep(self) -> None:
        """Purge runs past their grace period, and users no live run owns (left by a restart)."""
        await asyncio.sleep(5)
        while True:
            try:
                now = time.time()
                for run in list(self.store.runs.values()):
                    if run.status in ("done", "error") and not getattr(run, "purged", False) and now - (run.ended_at or run.created) > self.s.keep_s:
                        run.purged = True  # type: ignore[attr-defined]
                        await self.purge_run(run.id, run)
                # Orphans: anything named after a run this API does not know (a restart, or a purge
                # that failed half-way, e.g. while Connect was down, leaving connectors behind).
                names = list(await self.admin.users()) + list(await self.admin.topics("run-"))
                if self.s.connect_url:
                    r = await self.http.get(f"{self.s.connect_url}/connectors", timeout=5)
                    if r.status_code == 200:
                        names += r.json()
                live = {rid for rid, run in self.store.runs.items() if not getattr(run, "purged", False)}
                for rid in sorted({m.group(1) for n in names if (m := RUN_NAME.match(n))} - live):
                    await self.purge_run(rid)
            except Exception as e:  # never let the sweeper die
                log.warning("kafka sweep: %s", e)
            await asyncio.sleep(min(120, max(20, self.s.keep_s / 3)))

    def client_conf(self, run: Run) -> dict:
        return sasl(self.s.bootstrap, run.user, run.password)
