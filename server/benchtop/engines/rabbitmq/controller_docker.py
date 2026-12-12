"""Controller driver for Docker Compose: nodes are containers labelled
``rabbitmq-lab.node=<name>``, found through the Docker socket."""

from __future__ import annotations

import io
import logging
import os
import tarfile
import time

from .controller import COOKIE, Driver, NodeError, image_ref

log = logging.getLogger("benchtop.rabbitmq.controller.docker")


class DockerDriver(Driver):
    name = "docker"

    def __init__(self) -> None:
        import docker

        self.client = docker.from_env()
        self.project = os.getenv("BENCHTOP_RABBITMQ_PROJECT", "rabbitmq-lab")
        self.perf_image = os.getenv("BENCHTOP_RABBITMQ_PERFTEST_IMAGE", "pivotalrabbitmq/perf-test:latest")
        self.detached_nets: dict[str, list[tuple[str, list[str]]]] = {}  # container name -> [(network, aliases)]

    # ------------------------------------------------------------ lookups
    def container(self, node: str, sandbox: str | None = None):
        labels = [f"rabbitmq-lab.node={node}"]
        labels.append(f"rabbitmq-lab.sandbox={sandbox}" if sandbox else f"rabbitmq-lab.project={self.project}")
        found = self.client.containers.list(all=True, filters={"label": labels})
        if not found:
            raise NodeError(404, f"No node `{node}`" + (f" in sandbox {sandbox}" if sandbox else ""))
        return found[0]

    def containers(self, sandbox: str | None = None) -> list:
        label = f"rabbitmq-lab.sandbox={sandbox}" if sandbox else f"rabbitmq-lab.project={self.project}"
        cs = self.client.containers.list(all=True, filters={"label": [label, "rabbitmq-lab.node"]})
        return sorted(cs, key=lambda c: c.labels.get("rabbitmq-lab.node", ""))

    def ping(self) -> None:
        self.client.ping()

    def node_names(self, sandbox: str | None = None) -> list[str]:
        return [c.labels["rabbitmq-lab.node"] for c in self.containers(sandbox)]

    def status(self, node: str, sandbox: str | None = None) -> str:
        return self.container(node, sandbox).status

    def detached(self, node: str, sandbox: str | None = None) -> bool:
        try:
            return self.container(node, sandbox).name in self.detached_nets
        except NodeError:
            return False

    def network(self) -> str:
        ref = self.containers()[0]
        ref.reload()
        return next(iter(ref.attrs["NetworkSettings"]["Networks"]))

    # ------------------------------------------------------------ exec and node ops
    def exec(self, node: str, argv: list[str], timeout: float = 30, sandbox: str | None = None) -> dict:
        c = self.container(node, sandbox)
        if c.status != "running":
            return {"code": 1, "output": f"{node} is not running (container {c.status}).", "duration_ms": 0}
        started = time.monotonic()
        # `timeout` inside the container keeps a hung rabbitmqctl from hanging the lab.
        res = c.exec_run(["timeout", str(int(timeout)), *argv], demux=False, environment={"RABBITMQ_CTL_ERL_ARGS": f"-setcookie {COOKIE}"})
        out = (res.output or b"").decode("utf-8", "replace")
        if res.exit_code == 124:
            out += f"\n(timed out after {int(timeout)} s)"
        return {"code": res.exit_code, "output": out[-60_000:], "duration_ms": round((time.monotonic() - started) * 1000)}

    def upgrade(self, c, node: str, sandbox: str, image: str):
        """Replace a sandbox node's container with another image, keeping its data
        volume, its config files and its cookie: what a package upgrade does on a VM."""
        c.reload()
        cfg, _ = c.get_archive("/etc/rabbitmq")
        cfg = b"".join(cfg)
        env = {k: v for k, v in (e.split("=", 1) for e in c.attrs["Config"]["Env"]) if k.startswith("RABBITMQ_")}
        labels = dict(c.attrs["Config"]["Labels"])
        name, net = c.name, f"rmqlab-sbx-{sandbox}"
        mounts = {m["Name"]: {"bind": m["Destination"], "mode": "rw"} for m in c.attrs.get("Mounts", []) if m.get("Type") == "volume"}
        if not mounts:
            raise NodeError(409, "This sandbox node has no data volume; reset the sandbox and try again.")
        try:
            c.stop(timeout=60)
        except Exception:
            pass
        c.remove(force=True)
        new = self.client.containers.create(image_ref(image), name=name, hostname=node, network=net, mem_limit="768m",
                                            environment=env, labels=labels, volumes=mounts)
        new.put_archive("/etc", cfg)
        new.start()
        return new

    def node_op(self, op: str, node: str, sandbox: str | None = None, image: str | None = None) -> str:
        c = self.container(node, sandbox)
        if op == "upgrade":
            return self.upgrade(c, node, sandbox or "", image or "").status
        if op == "stop":
            c.stop(timeout=60)
        elif op == "start":
            c.start()
        elif op == "kill":
            c.kill()
        elif op == "restart":
            c.restart(timeout=60)
        elif op == "pause":
            c.pause()
        elif op == "unpause":
            c.unpause()
        elif op == "disconnect":
            c.reload()
            saved = []
            for name, info in c.attrs["NetworkSettings"]["Networks"].items():
                saved.append((name, info.get("Aliases") or [node]))
                self.client.networks.get(name).disconnect(c)
            self.detached_nets[c.name] = saved
        elif op == "connect":
            for name, aliases in self.detached_nets.pop(c.name, []):
                self.client.networks.get(name).connect(c, aliases=[a for a in aliases if a != c.id[:12]])
        c.reload()
        return c.status

    # ------------------------------------------------------------ PerfTest
    def perf_run(self, args: list[str], seconds: int) -> str:
        out = self.client.containers.run(self.perf_image, [*args, "-z", str(seconds)], network=self.network(), remove=True, stdout=True, stderr=True, mem_limit="512m")
        return out.decode("utf-8", "replace")

    def perf_start(self, args: list[str], seconds: int) -> None:
        self.client.containers.run(self.perf_image, [*args, "-z", str(seconds)], network=self.network(), detach=True,
                                   mem_limit="768m", labels={"rabbitmq-lab.perf": "1", "rabbitmq-lab.project": self.project})

    def perf_clear(self) -> None:
        for c in self.client.containers.list(all=True, filters={"label": "rabbitmq-lab.perf"}):
            try:
                c.remove(force=True)
            except Exception:
                pass

    # ------------------------------------------------------------ sandboxes
    @staticmethod
    def put_file(c, path: str, text: str) -> None:
        data = text.encode()
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo(os.path.basename(path))
            info.size, info.mode, info.uid, info.gid = len(data), 0o644, 999, 999
            tar.addfile(info, io.BytesIO(data))
        buf.seek(0)
        c.put_archive(os.path.dirname(path), buf.getvalue())

    def sandbox_create(self, sid: str, names: list[str], files: dict[str, dict[str, str]], images: dict[str, str]) -> None:
        net_name = f"rmqlab-sbx-{sid}"
        net = self.client.networks.create(net_name, labels={"rabbitmq-lab.sandbox": sid})
        for n in names:
            c = self.client.containers.create(
                image_ref(images[n]), name=f"{net_name}-{n}", hostname=n, network=net_name, mem_limit="768m",
                environment={"RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS": f"-setcookie {COOKIE}", "RABBITMQ_CTL_ERL_ARGS": f"-setcookie {COOKIE}"},
                labels={"rabbitmq-lab.sandbox": sid, "rabbitmq-lab.node": n},
                # A named data volume, so `lab upgrade` can swap the image and keep the node's data.
                volumes={self.client.volumes.create(f"{net_name}-{n}-data", labels={"rabbitmq-lab.sandbox": sid}).name: {"bind": "/var/lib/rabbitmq", "mode": "rw"}},
            )
            for fname, text in files[n].items():
                self.put_file(c, f"/etc/rabbitmq/{fname}", text)
            c.start()
        # The lab's own network can reach sandbox nodes too (management API checks).
        for c in self.client.containers.list(filters={"label": [f"rabbitmq-lab.project={self.project}", "rabbitmq-lab.role=lab"]}):
            try:
                net.connect(c)
            except Exception:
                pass

    def sandbox_delete(self, sid: str) -> None:
        for c in self.client.containers.list(all=True, filters={"label": f"rabbitmq-lab.sandbox={sid}"}):
            c.remove(force=True)
        for n in self.client.networks.list(filters={"label": f"rabbitmq-lab.sandbox={sid}"}):
            try:
                n.reload()  # the listed object's container list is stale; the lab's container is still attached
                for c in n.containers:
                    try:
                        n.disconnect(c, force=True)
                    except Exception:
                        pass
                n.remove()
            except Exception as e:
                log.warning("could not remove sandbox network %s: %s", n.name, e)
        for v in self.client.volumes.list(filters={"label": f"rabbitmq-lab.sandbox={sid}"}):
            try:
                v.remove(force=True)
            except Exception:
                pass

    def sandbox_list(self) -> list[dict]:
        out: dict[str, str] = {}
        for c in self.client.containers.list(all=True, filters={"label": "rabbitmq-lab.sandbox"}):
            sid = c.labels.get("rabbitmq-lab.sandbox", "")
            created = c.attrs.get("Created", "")
            if sid and (sid not in out or created < out[sid]):
                out[sid] = created
        return [{"sid": k, "created": v} for k, v in out.items()]

    def sandbox_nodes(self, sid: str) -> list[dict]:
        return [{"node": c.labels["rabbitmq-lab.node"], "container": c.status, "image": c.image.tags[0] if c.image.tags else c.image.short_id} for c in self.containers(sid)]

    def sandbox_logs(self, sid: str, node: str, tail: int) -> tuple[str, str]:
        c = self.container(node, sid)
        return c.status, c.logs(tail=tail).decode(errors="replace")
