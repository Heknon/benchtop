"""The controller: the only part of the lab that can touch the cluster's machines.

It holds the keys to the nodes (the Docker socket under Compose, a Kubernetes
service account on OpenShift), so it runs as its own service and exposes a small,
fixed set of operations:

* node operations: stop, start, kill, restart, disconnect from / reconnect to the network
* rabbitmqctl, rabbitmq-diagnostics, rabbitmq-plugins, rabbitmq-queues,
  rabbitmq-upgrade and rabbitmqadmin inside a node (argv only, never a shell)
* broker-level faults: a low memory watermark, a high disk limit, a short consumer timeout
* PerfTest runs against the cluster
* sandboxes: throwaway clusters a learner may break (join, reset, upgrade, configure)

It also acts as the ``cluster`` service of the pipeline scenario (``/_stats``, ``/_chaos``).

The operations are written once, here; a driver does the node-level work:
``controller_docker`` (``BENCHTOP_CONTROLLER_DRIVER=docker``) or
``controller_k8s`` (``kubernetes``, the default inside a pod).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shlex
import time
from typing import Any

import httpx

log = logging.getLogger("benchtop.rabbitmq.controller")

TOOLS = {"rabbitmqctl", "rabbitmq-diagnostics", "rabbitmq-plugins", "rabbitmq-queues", "rabbitmq-upgrade", "rabbitmqadmin", "rabbitmq-streams"}
NODE_OPS = {"stop", "start", "kill", "restart", "disconnect", "connect", "pause", "unpause", "upgrade"}
COOKIE = os.getenv("BENCHTOP_RABBITMQ_ERLANG_COOKIE", "rabbitmq-lab-cookie")
MAX_OUTPUT = 60_000


class ControllerClient:
    """What the lab uses to talk to the controller service."""

    def __init__(self, url: str, http: httpx.AsyncClient):
        self.url = url.rstrip("/")
        self.http = http

    async def exec(self, node: str, argv: list[str], sandbox: str | None = None, timeout: float = 30) -> dict:
        r = await self.http.post(f"{self.url}/exec", json={"node": node, "argv": argv, "sandbox": sandbox, "timeout": timeout}, timeout=timeout + 5)
        r.raise_for_status()
        return r.json()

    async def node_action(self, op: str, node: str, sandbox: str | None = None) -> dict:
        r = await self.http.post(f"{self.url}/node", json={"op": op, "node": node, "sandbox": sandbox}, timeout=90)
        r.raise_for_status()
        return r.json()

    async def stats(self) -> dict:
        r = await self.http.get(f"{self.url}/_stats", timeout=5)
        r.raise_for_status()
        return r.json()

    async def sandbox_logs(self, sid: str, node: str = "sbx1", tail: int = 60) -> dict:
        r = await self.http.get(f"{self.url}/sandbox/{sid}/logs", params={"node": node, "tail": tail}, timeout=20)
        r.raise_for_status()
        return r.json()

    async def sandbox(self, method: str, sid: str, body: dict | None = None) -> dict:
        r = await self.http.request(method, f"{self.url}/sandbox/{sid}", json=body, timeout=180)
        if r.status_code >= 400:
            raise RuntimeError(r.json().get("detail", f"HTTP {r.status_code}"))
        return r.json()

    async def sandboxes(self) -> list[dict]:
        r = await self.http.get(f"{self.url}/sandboxes", timeout=20)
        r.raise_for_status()
        return r.json()

    async def perf_test(self, args: list[str], seconds: int) -> dict:
        r = await self.http.post(f"{self.url}/perf-test", json={"args": args, "seconds": seconds}, timeout=seconds + 60)
        r.raise_for_status()
        return r.json()


# ---------------------------------------------------------------- the service

from pydantic import BaseModel  # noqa: E402


class ExecRequest(BaseModel):
    node: str = "rmq1"
    argv: list[str]
    sandbox: str | None = None
    timeout: float = 30


class NodeRequest(BaseModel):
    op: str
    node: str
    sandbox: str | None = None
    image: str | None = None


class PerfRequest(BaseModel):
    args: list[str]
    seconds: int = 20


class SandboxRequest(BaseModel):
    nodes: int = 1
    image: str = "rabbitmq:3.13-management"
    images: list[str] | None = None  # per node, for mixed-version clusters
    config: str = ""
    advanced: str | None = None
    enabled_plugins: str = "[rabbitmq_management,rabbitmq_prometheus]."
    cluster: bool = True  # peer discovery between the sandbox nodes


IMAGE_RE = re.compile(r"rabbitmq:[34]\.\d+(\.\d+)?-management")
# Clusters without Docker Hub access pull the official images through a mirror:
# BENCHTOP_RABBITMQ_IMAGE_PREFIX=registry.example.com/dockerhub/library/
IMAGE_PREFIX = os.getenv("BENCHTOP_RABBITMQ_IMAGE_PREFIX", "")


def image_ref(image: str) -> str:
    return IMAGE_PREFIX + image if IMAGE_PREFIX and not image.startswith(IMAGE_PREFIX) else image


class NodeError(Exception):
    """A driver could not do what was asked; ``status`` is the HTTP status to answer with."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


class Driver:
    """Node-level primitives. Every method is blocking; the service calls them from a thread pool."""

    name = "abstract"

    def ping(self) -> None: ...
    def node_names(self, sandbox: str | None = None) -> list[str]: raise NotImplementedError
    def status(self, node: str, sandbox: str | None = None) -> str: raise NotImplementedError
    def detached(self, node: str, sandbox: str | None = None) -> bool: return False
    def exec(self, node: str, argv: list[str], timeout: float = 30, sandbox: str | None = None) -> dict: raise NotImplementedError
    def node_op(self, op: str, node: str, sandbox: str | None = None, image: str | None = None) -> str: raise NotImplementedError
    def perf_run(self, args: list[str], seconds: int) -> str: raise NotImplementedError
    def perf_start(self, args: list[str], seconds: int) -> None: raise NotImplementedError
    def perf_clear(self) -> None: ...
    def sandbox_create(self, sid: str, names: list[str], files: dict[str, dict[str, str]], images: dict[str, str]) -> None: raise NotImplementedError
    def sandbox_delete(self, sid: str) -> None: raise NotImplementedError
    def sandbox_list(self) -> list[dict]: raise NotImplementedError
    def sandbox_nodes(self, sid: str) -> list[dict]: raise NotImplementedError
    def sandbox_logs(self, sid: str, node: str, tail: int) -> tuple[str, str]: raise NotImplementedError


def make_driver(name: str | None = None) -> Driver:
    name = (name or os.getenv("BENCHTOP_CONTROLLER_DRIVER") or ("kubernetes" if os.getenv("KUBERNETES_SERVICE_HOST") else "docker")).lower()
    if name == "docker":
        from .controller_docker import DockerDriver

        return DockerDriver()
    if name in ("kubernetes", "k8s", "openshift"):
        from .controller_k8s import KubernetesDriver

        return KubernetesDriver()
    raise ValueError(f"unknown controller driver {name!r}; expected docker or kubernetes")


def sandbox_files(names: list[str], req: SandboxRequest) -> dict[str, dict[str, str]]:
    """The files each sandbox node starts with, under /etc/rabbitmq."""
    peer = ""
    if req.cluster and len(names) > 1:
        peer = "cluster_formation.peer_discovery_backend = classic_config\n" + "".join(f"cluster_formation.classic_config.nodes.{i + 1} = rabbit@{n}\n" for i, n in enumerate(names))
    base = "loopback_users = none\n"
    files = {"rabbitmq.conf": base + peer + (req.config or ""), "enabled_plugins": req.enabled_plugins}
    if req.advanced:
        files["advanced.config"] = req.advanced
    return {n: dict(files) for n in names}


def create_controller_app(driver: Driver | None = None):  # noqa: C901
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import JSONResponse

    driver = driver or make_driver()
    app = FastAPI(title="Benchtop RabbitMQ controller")
    faults: dict[str, Any] = {}

    @app.exception_handler(NodeError)
    async def _node_error(_request, exc: NodeError):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status)

    def run_exec(node: str, argv: list[str], timeout: float = 30, sandbox: str | None = None) -> dict:
        return driver.exec(node, argv, timeout, sandbox)

    def ctl(node: str, *args: str, sandbox: str | None = None) -> dict:
        return run_exec(node, ["rabbitmqctl", *args], sandbox=sandbox)

    @app.get("/healthz")
    def healthz() -> dict:
        driver.ping()
        return {"ok": True, "driver": driver.name}

    @app.post("/exec")
    def exec_(req: ExecRequest) -> dict:
        if not req.argv or req.argv[0] not in TOOLS:
            raise HTTPException(400, f"Only {', '.join(sorted(TOOLS))} can run on a node.")
        return run_exec(req.node, req.argv, min(req.timeout, 120), req.sandbox)

    def node_op(op: str, node: str, sandbox: str | None = None, image: str | None = None) -> dict:
        if op not in NODE_OPS:
            raise HTTPException(400, f"Unknown operation {op}")
        if op == "upgrade":
            if not sandbox or not image:
                raise HTTPException(400, "upgrade needs a sandbox node and an image")
            if not IMAGE_RE.fullmatch(image):
                raise HTTPException(400, "Use an official image like rabbitmq:3.13-management or rabbitmq:4.1-management.")
        status = driver.node_op(op, node, sandbox, image)
        if sandbox is None:
            if op in ("stop", "kill", "disconnect", "pause"):
                faults[f"node_{op}"] = node
            else:
                for k in ("node_stop", "node_kill", "node_disconnect", "node_pause"):
                    if faults.get(k) == node:
                        faults.pop(k)
        out = {"node": node, "op": op, "container": status}
        if image:
            out["image"] = image
        return out

    @app.post("/node")
    def node(req: NodeRequest) -> dict:
        return node_op(req.op, req.node, req.sandbox)

    @app.get("/_stats")
    def stats() -> dict:
        out = [{"node": n, "container": driver.status(n), "detached": driver.detached(n)} for n in driver.node_names()]
        return {"nodes": out, "faults": faults, "active": bool(faults)}

    @app.post("/_chaos")
    def chaos(body: dict) -> dict:
        """Cluster faults for experiments and incidents. ``reset`` heals everything."""
        if body.get("reset"):
            heal()
            return stats()
        for op in ("stop", "kill", "disconnect", "pause", "restart", "start", "connect"):
            if body.get(f"node_{op}"):
                node_op(op, body[f"node_{op}"])
        if "memory_watermark" in body:
            spec = body["memory_watermark"]
            ctl(spec.get("node", "rmq1"), "set_vm_memory_high_watermark", "absolute", str(spec.get("value", "50MB")))
            faults["memory_watermark"] = spec
        if "disk_limit" in body:
            spec = body["disk_limit"]
            ctl(spec.get("node", "rmq1"), "set_disk_free_limit", str(spec.get("value", "1000GB")))
            faults["disk_limit"] = spec
        if "policy" in body:
            spec = body["policy"]
            ctl(spec.get("node", "rmq1"), "set_policy", "-p", spec.get("vhost", "/"), "--apply-to", spec.get("apply_to", "queues"),
                "--priority", str(spec.get("priority", 0)), spec["name"], spec["pattern"], json.dumps(spec["definition"]))
            faults.setdefault("policies", []).append([spec.get("vhost", "/"), spec["name"]])
        if "perf_test" in body:
            spec = body["perf_test"]
            driver.perf_clear()
            args = [a for a in spec.get("args", []) if a not in ("-z", "--time")]
            driver.perf_start(args, max(5, min(int(spec.get("seconds", 60)), 900)))
            faults["perf_test"] = spec
        if "many_queues" in body:
            # Thousands of idle queues in a throwaway vhost, declared in one call on rmq1.
            n = max(1, min(int(body["many_queues"].get("count", 5000)), 20000))
            ctl("rmq1", "add_vhost", "lab-many")
            run_exec("rmq1", ["rabbitmqctl", "eval",
                f'[rabbit_amqqueue:declare(rabbit_misc:r(<<"lab-many">>, queue, list_to_binary("q." ++ integer_to_list(N))), true, false, [], none, <<"lab">>) || N <- lists:seq(1, {n})], ok.'], 300)
            faults["many_queues"] = n
        if "consumer_timeout_ms" in body:
            for n in driver.node_names():
                run_exec(n, ["rabbitmqctl", "eval", f"application:set_env(rabbit, consumer_timeout, {int(body['consumer_timeout_ms'])})."])
            faults["consumer_timeout_ms"] = body["consumer_timeout_ms"]
            # A channel reads consumer_timeout when it opens, so the change reaches
            # only new channels: close the pipeline's connections, as the rolling
            # restart that ships such a config change would, and let them reconnect.
            ctl("rmq1", "close_all_connections", "-p", "pipeline", "config change")
        return stats()

    def heal() -> None:
        for n in driver.node_names():
            try:
                if driver.status(n) == "paused":
                    driver.node_op("unpause", n)
                if driver.detached(n):
                    driver.node_op("connect", n)
                if driver.status(n) != "running":
                    driver.node_op("start", n)
            except Exception as e:
                log.warning("heal %s: %s", n, e)
        for n in driver.node_names():
            if "memory_watermark" in faults:
                run_exec(n, ["rabbitmqctl", "set_vm_memory_high_watermark", "0.6"])
            if "disk_limit" in faults:
                run_exec(n, ["rabbitmqctl", "set_disk_free_limit", "1GB"])
            if "consumer_timeout_ms" in faults:
                run_exec(n, ["rabbitmqctl", "eval", "application:set_env(rabbit, consumer_timeout, 1800000)."])
        try:
            driver.perf_clear()
        except Exception as e:
            log.warning("could not remove PerfTest runs: %s", e)
        if "perf_test" in faults:  # queues PerfTest left behind (no consumer ever attached, so no auto-delete)
            r = ctl("rmq1", "list_queues", "-p", "/", "name", "--no-table-headers", "-q")
            for qn in r.get("output", "").split():
                if qn.startswith("perf."):
                    ctl("rmq1", "delete_queue", "-p", "/", qn)
        if "many_queues" in faults:
            run_exec("rmq1", ["rabbitmqctl", "delete_vhost", "lab-many"], 300)
        for vhost, name in faults.get("policies", []):
            try:
                ctl("rmq1", "clear_policy", "-p", vhost, name)
            except Exception:
                pass
        faults.clear()

    # ------------------------------------------------------------ PerfTest
    @app.post("/perf-test")
    def perf(req: PerfRequest) -> dict:
        seconds = max(5, min(req.seconds, 120))
        args = [a for a in req.args if a not in ("-z", "--time")]
        started = time.monotonic()
        out = driver.perf_run(args, seconds)
        return {"output": out[-MAX_OUTPUT:], "duration_ms": round((time.monotonic() - started) * 1000)}

    # ------------------------------------------------------------ sandboxes
    def sandbox_state(sid: str) -> dict:
        return {"id": sid, "nodes": driver.sandbox_nodes(sid)}

    @app.get("/sandboxes")
    def list_sandboxes() -> list[dict]:
        """Every sandbox cluster that exists, with when its first node was created."""
        return driver.sandbox_list()

    @app.get("/sandbox/{sid}")
    def get_sandbox(sid: str) -> dict:
        return sandbox_state(sid)

    @app.post("/sandbox/{sid}")
    def create_sandbox(sid: str, req: SandboxRequest) -> dict:
        if not re.fullmatch(r"[a-z0-9-]{1,40}", sid):
            raise HTTPException(400, "Sandbox ids are lowercase letters, digits and dashes.")
        names = [f"sbx{k + 1}" for k in range(max(1, min(req.nodes, 4)))]
        images = {n: ((req.images or [])[i] if req.images and i < len(req.images) else req.image) for i, n in enumerate(names)}
        for image in images.values():
            if not IMAGE_RE.fullmatch(image):
                raise HTTPException(400, f"{image} is not an official rabbitmq:3.x/4.x-management image.")
        driver.sandbox_delete(sid)
        driver.sandbox_create(sid, names, sandbox_files(names, req), images)
        return sandbox_state(sid)

    @app.delete("/sandbox/{sid}")
    def delete_sandbox(sid: str) -> dict:
        driver.sandbox_delete(sid)
        return {"id": sid, "deleted": True}

    @app.get("/sandbox/{sid}/logs")
    def sandbox_logs(sid: str, node: str = "sbx1", tail: int = 60) -> dict:
        status, logs = driver.sandbox_logs(sid, node, min(tail, 400))
        return {"node": node, "container": status, "logs": logs}

    @app.post("/sandbox/{sid}/node")
    def sandbox_node(sid: str, req: NodeRequest) -> dict:
        return node_op(req.op, req.node, sid, req.image)

    return app


def parse_console(line: str) -> tuple[str, list[str]]:
    """Split a console line into (kind, argv). Kinds: tool, lab, empty."""
    try:
        argv = shlex.split(line)
    except ValueError as e:
        raise ValueError(f"Could not parse that line: {e}")
    if not argv:
        return "empty", []
    if argv[0] == "lab":
        return "lab", argv[1:]
    if argv[0] == "perf-test":
        return "perf", argv[1:]
    if argv[0] in TOOLS:
        return "tool", argv
    raise ValueError(f"`{argv[0]}` isn't available here. The console runs {', '.join(sorted(TOOLS))} on a node, `perf-test`, and `lab stop|start|kill|restart|disconnect|connect <node>`.")


def sync(fn):
    """Run a blocking docker call from async code."""
    async def wrapper(*a, **kw):
        return await asyncio.to_thread(fn, *a, **kw)
    return wrapper
