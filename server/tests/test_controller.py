"""The RabbitMQ controller service over a fake driver: the logic both drivers share."""

import pytest
from fastapi.testclient import TestClient

from benchtop.engines.rabbitmq.controller import Driver, NodeError, create_controller_app, parse_console


class FakeDriver(Driver):
    name = "fake"

    def __init__(self):
        self.nodes = {n: "running" for n in ("rmq1", "rmq2", "rmq3")}
        self.isolated: set[str] = set()
        self.execs: list[tuple[str, list[str]]] = []
        self.sandboxes: dict[str, dict] = {}
        self.perf: list = []

    def node_names(self, sandbox=None):
        return sorted(self.sandboxes[sandbox]["nodes"]) if sandbox else sorted(self.nodes)

    def status(self, node, sandbox=None):
        table = self.sandboxes[sandbox]["nodes"] if sandbox else self.nodes
        if node not in table:
            raise NodeError(404, f"No node `{node}`")
        return table[node]

    def detached(self, node, sandbox=None):
        return node in self.isolated

    def exec(self, node, argv, timeout=30, sandbox=None):
        self.execs.append((node, argv))
        return {"code": 0, "output": "ok", "duration_ms": 1}

    def node_op(self, op, node, sandbox=None, image=None):
        self.status(node, sandbox)
        table = self.sandboxes[sandbox]["nodes"] if sandbox else self.nodes
        table[node] = {"stop": "exited", "kill": "exited", "start": "running", "restart": "running", "pause": "paused", "unpause": "running"}.get(op, table[node])
        if op == "disconnect":
            self.isolated.add(node)
        if op == "connect":
            self.isolated.discard(node)
        return table[node]

    def perf_start(self, args, seconds):
        self.perf.append((args, seconds))

    def perf_clear(self):
        self.perf.clear()

    def perf_run(self, args, seconds):
        return f"ran {' '.join(args)} for {seconds}s"

    def sandbox_create(self, sid, names, files, images):
        self.sandboxes[sid] = {"nodes": {n: "running" for n in names}, "files": files, "images": images}

    def sandbox_delete(self, sid):
        self.sandboxes.pop(sid, None)

    def sandbox_list(self):
        return [{"sid": s, "created": "2026-01-01T00:00:00Z"} for s in self.sandboxes]

    def sandbox_nodes(self, sid):
        sb = self.sandboxes.get(sid, {"nodes": {}, "images": {}})
        return [{"node": n, "container": s, "image": sb["images"].get(n)} for n, s in sorted(sb["nodes"].items())]

    def sandbox_logs(self, sid, node, tail):
        return self.status(node, sid), "booted"


@pytest.fixture
def ctl():
    d = FakeDriver()
    return TestClient(create_controller_app(d)), d


def test_only_rabbit_tools_run_on_nodes(ctl):
    c, d = ctl
    assert c.post("/exec", json={"node": "rmq1", "argv": ["sh", "-c", "id"]}).status_code == 400
    assert c.post("/exec", json={"node": "rmq1", "argv": ["rabbitmqctl", "status"]}).json()["code"] == 0


def test_faults_are_tracked_and_healed(ctl):
    c, d = ctl
    s = c.post("/_chaos", json={"node_stop": "rmq2", "node_disconnect": "rmq3", "memory_watermark": {"value": "50MB"}, "perf_test": {"args": ["-x", "1"], "seconds": 30}}).json()
    assert s["faults"]["node_stop"] == "rmq2" and s["faults"]["node_disconnect"] == "rmq3" and s["active"]
    assert d.perf and d.nodes["rmq2"] == "exited" and "rmq3" in d.isolated
    healed = c.post("/_chaos", json={"reset": True}).json()
    assert healed["faults"] == {} and not healed["active"]
    assert all(st == "running" for st in d.nodes.values()) and not d.isolated and not d.perf
    assert ("rmq1", ["rabbitmqctl", "set_vm_memory_high_watermark", "0.6"]) in d.execs


def test_unknown_node_is_404(ctl):
    c, _ = ctl
    assert c.post("/node", json={"op": "stop", "node": "rmq9"}).status_code == 404
    assert c.post("/node", json={"op": "explode", "node": "rmq1"}).status_code == 400


def test_sandbox_lifecycle_and_image_rules(ctl):
    c, d = ctl
    r = c.post("/sandbox/abc", json={"nodes": 3, "config": "cluster_name = t\n"}).json()
    assert [n["node"] for n in r["nodes"]] == ["sbx1", "sbx2", "sbx3"]
    conf = d.sandboxes["abc"]["files"]["sbx1"]["rabbitmq.conf"]
    assert "classic_config.nodes.3 = rabbit@sbx3" in conf and conf.endswith("cluster_name = t\n")
    assert c.post("/sandbox/x", json={"image": "evil/rabbitmq:latest"}).status_code == 400
    assert c.post("/sandbox/y", json={"image": "rabbitmq:4.1-management"}).status_code == 200
    assert c.post("/sandbox/Bad_Id", json={}).status_code == 400
    assert c.post("/sandbox/abc/node", json={"op": "upgrade", "node": "sbx1", "image": "busybox"}).status_code == 400
    assert c.post("/sandbox/abc/node", json={"op": "stop", "node": "sbx2"}).json()["container"] == "exited"
    assert c.get("/sandbox/abc/logs?node=sbx1").json()["logs"] == "booted"
    assert {s["sid"] for s in c.get("/sandboxes").json()} == {"abc", "y"}
    c.delete("/sandbox/abc")
    assert "abc" not in d.sandboxes


def test_parse_console():
    assert parse_console("rabbitmqctl list_queues -p '/x y'") == ("tool", ["rabbitmqctl", "list_queues", "-p", "/x y"])
    assert parse_console("lab stop rmq2") == ("lab", ["stop", "rmq2"])
    with pytest.raises(ValueError):
        parse_console("rm -rf /")


def test_k8s_signal_script_spares_its_own_shell():
    from benchtop.engines.rabbitmq.controller_k8s import _signal_script

    s = _signal_script("STOP")
    assert '"$$"' in s and "beam.smp" in s and "kill -STOP" in s
