"""The Kafka controller: the only part of the lab that can stop and start brokers.

It holds the keys to the brokers (the Docker socket under Compose, a Kubernetes
service account on OpenShift, or ``scripts/lab.sh`` on a laptop), so it runs as its
own service (``python -m benchtop kafka-controller``) with a fixed set of
operations on the three brokers ``kafka1..kafka3``:

==========  ===================================================================
kill        SIGKILL the broker (a crash): ``docker kill``; Kubernetes scales the
            broker's single-replica StatefulSet to 0 and deletes the pod with no
            grace period; locally ``lab.sh kill N``
start       start it again: ``docker start``; scale to 1; ``lab.sh start N``
status      running or stopped, per broker
==========  ===================================================================

It is also the ``cluster`` service of the order platform scenario: ``/_chaos``
with ``{"broker_kill": 2}`` kills broker 2, ``{"reset": true}`` starts every broker
and waits until each is back in the cluster, and ``/_stats`` lists the brokers.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

log = logging.getLogger("benchtop.kafka.controller")

BROKERS = ("kafka1", "kafka2", "kafka3")


class ControllerError(Exception):
    pass


class LocalDriver:
    """scripts/lab.sh on this machine (no containers)."""

    name = "local"

    def __init__(self) -> None:
        here = Path(__file__).resolve()
        self.lab = os.getenv("BENCHTOP_KAFKA_LAB_SH", str(here.parents[4] / "courses" / "kafka" / "scripts" / "lab.sh"))
        self.dir = Path(os.getenv("KAFKA_LAB", "/tmp/kafka-course-lab"))

    def op(self, op: str, broker: str) -> str:
        n = broker[-1]
        subprocess.run(["sh", self.lab, {"kill": "kill", "start": "start"}[op], n], check=False, capture_output=True, timeout=30)
        for _ in range(50 if op == "kill" else 0):
            if self.status(broker) == "stopped":
                break
            time.sleep(0.1)
        return self.status(broker)

    def status(self, broker: str) -> str:
        pid = self.dir / "pids" / f"broker{broker[-1]}"
        try:
            stat = Path(f"/proc/{int(pid.read_text())}/stat").read_text()
        except (OSError, ValueError):
            return "stopped"
        # A killed process whose parent never reaps it stays as a zombie (state Z).
        return "stopped" if stat.rsplit(")", 1)[1].split()[0] in ("Z", "X") else "running"


class DockerDriver:
    """The Docker Engine API over its socket; containers are named ``<project>-kafkaN-1``."""

    name = "docker"

    def __init__(self) -> None:
        self.sock = os.getenv("DOCKER_SOCKET", "/var/run/docker.sock")
        self.project = os.getenv("COMPOSE_PROJECT_NAME", "benchtop")

    def _call(self, method: str, path: str) -> dict:
        import http.client
        import socket

        class Conn(http.client.HTTPConnection):
            def connect(s):  # noqa: N805
                s.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.sock.connect(self.sock)

        c = Conn("localhost", timeout=30)
        c.request(method, path)
        r = c.getresponse()
        body = r.read()
        if r.status >= 400 and r.status != 304:
            raise ControllerError(f"docker {method} {path}: {r.status} {body[:200]!r}")
        return json.loads(body) if body.strip().startswith(b"{") else {}

    def _name(self, broker: str) -> str:
        return f"{self.project}-{broker}-1"

    def op(self, op: str, broker: str) -> str:
        self._call("POST", f"/containers/{self._name(broker)}/{'kill?signal=KILL' if op == 'kill' else 'start'}")
        return self.status(broker)

    def status(self, broker: str) -> str:
        try:
            st = self._call("GET", f"/containers/{self._name(broker)}/json")
            return "running" if st.get("State", {}).get("Running") else "stopped"
        except ControllerError:
            return "missing"


class KubernetesDriver:
    """Single-replica StatefulSets labelled ``benchtop.dev/role=kafka-broker`` and
    ``benchtop.dev/node=kafka1..3`` (the Helm chart creates them)."""

    name = "kubernetes"

    def __init__(self) -> None:
        from kubernetes import client, config

        try:
            config.load_incluster_config()
        except config.ConfigException:
            config.load_kube_config()
        self.core, self.apps = client.CoreV1Api(), client.AppsV1Api()
        path = "/var/run/secrets/kubernetes.io/serviceaccount/namespace"
        self.ns = os.getenv("BENCHTOP_K8S_NAMESPACE") or (open(path).read().strip() if os.path.exists(path) else "default")

    def _sts(self, broker: str):
        items = self.apps.list_namespaced_stateful_set(self.ns, label_selector=f"benchtop.dev/role=kafka-broker,benchtop.dev/node={broker}").items
        if not items:
            raise ControllerError(f"no StatefulSet for {broker}")
        return items[0]

    def op(self, op: str, broker: str) -> str:
        sts = self._sts(broker)
        self.apps.patch_namespaced_stateful_set_scale(sts.metadata.name, self.ns, {"spec": {"replicas": 0 if op == "kill" else 1}})
        if op == "kill":
            for pod in self.core.list_namespaced_pod(self.ns, label_selector=f"benchtop.dev/role=kafka-broker,benchtop.dev/node={broker}").items:
                self.core.delete_namespaced_pod(pod.metadata.name, self.ns, grace_period_seconds=0)
        return self.status(broker)

    def status(self, broker: str) -> str:
        try:
            sts = self._sts(broker)
        except ControllerError:
            return "missing"
        return "running" if (sts.spec.replicas or 0) > 0 else "stopped"


def make_driver():
    name = os.getenv("BENCHTOP_KAFKA_CONTROLLER_DRIVER", "kubernetes" if os.getenv("KUBERNETES_SERVICE_HOST") else "docker")
    return {"local": LocalDriver, "docker": DockerDriver, "kubernetes": KubernetesDriver}[name]()


def wait_in_cluster(broker: str, timeout: float = 120) -> bool:
    """Back in the cluster: the engine's view of the brokers lists it (via its metadata)."""
    from confluent_kafka.admin import AdminClient

    conf = {"bootstrap.servers": os.getenv("BENCHTOP_KAFKA_BOOTSTRAP", "kafka1:9092"), "security.protocol": "SASL_PLAINTEXT", "sasl.mechanism": "SCRAM-SHA-512",
            "sasl.username": os.getenv("BENCHTOP_KAFKA_ADMIN_USER", "admin"), "sasl.password": os.getenv("BENCHTOP_KAFKA_ADMIN_PASSWORD", "admin-secret")}
    a = AdminClient(conf)
    want = int(broker[-1])
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if want in a.list_topics(timeout=5).brokers:
                return heal_scram(conf, a, want)
        except Exception:
            pass
        time.sleep(2)
    return False


def heal_scram(conf: dict, admin, want: int) -> bool:
    """A restarted broker has come back rejecting the admin's SCRAM login while the others
    accepted it (seen twice in the lab: the metadata log held the current credential, a second restart did
    not help). Log in on that broker alone; if it refuses, upsert the admin's credential
    with the same password, which every broker applies as a fresh record."""
    from confluent_kafka.admin import AdminClient, ScramCredentialInfo, ScramMechanism, UserScramCredentialUpsertion

    brokers = conf["bootstrap.servers"].split(",")
    if want - 1 >= len(brokers):
        return True
    one = conf | {"bootstrap.servers": brokers[want - 1]}
    for attempt in range(2):
        try:
            AdminClient(one).list_topics(timeout=8)
            return True
        except Exception as e:
            if attempt:
                log.warning("kafka%s still refuses the admin after re-issuing the credential: %s", want, e)
                return False
        log.warning("kafka%s rejects the admin's SCRAM login after restart; re-issuing the credential", want)
        info = ScramCredentialInfo(ScramMechanism.SCRAM_SHA_512, 8192)
        for f in admin.alter_user_scram_credentials([UserScramCredentialUpsertion(conf["sasl.username"], info, conf["sasl.password"].encode())]).values():
            f.result(timeout=15)
        time.sleep(3)
    return False


def create_controller_app():
    from fastapi import FastAPI, HTTPException

    app = FastAPI(title="Benchtop Kafka controller")
    driver = make_driver()
    faults: dict[str, str] = {}

    def check(broker: str) -> str:
        if broker not in BROKERS:
            raise HTTPException(400, f"Unknown broker {broker}; the lab has {', '.join(BROKERS)}.")
        return broker

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True, "driver": driver.name}

    @app.post("/broker/{broker}/{op}")
    def broker_op(broker: str, op: str) -> dict:
        if op not in ("kill", "start"):
            raise HTTPException(400, "Operations: kill, start")
        st = driver.op(op, check(broker))
        if op == "kill":
            faults[broker] = "killed"
        else:
            faults.pop(broker, None)
            # check the admin login once it has rejoined (and repair it): see heal_scram
            threading.Thread(target=wait_in_cluster, args=(broker,), daemon=True).start()
        return {"broker": broker, "status": st}

    @app.get("/_stats")
    def stats() -> dict:
        return {"brokers": [{"broker": b, "status": driver.status(b)} for b in BROKERS], "faults": faults, "active": bool(faults)}

    @app.post("/_chaos")
    def chaos(body: dict) -> dict:
        if body.get("reset"):
            steps = []
            for b in BROKERS:
                if driver.status(b) != "running":
                    driver.op("start", b)
                faults.pop(b, None)
            for b in BROKERS:
                steps.append({"step": f"{b} in the cluster", "ok": wait_in_cluster(b)})
            return stats() | {"steps": steps, "ok": all(s["ok"] for s in steps)}
        for b in ([body["broker_kill"]] if isinstance(body.get("broker_kill"), (str, int)) else body.get("broker_kill") or []):
            b = b if str(b).startswith("kafka") else f"kafka{b}"
            driver.op("kill", check(b))
            faults[b] = "killed"
        return stats()

    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_controller_app(), host="0.0.0.0", port=int(os.getenv("BENCHTOP_PORT", "8003")), log_level="warning")
