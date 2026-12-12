"""Controller driver for Kubernetes and OpenShift.

The shared cluster is three single-replica StatefulSets (one per node, so each
can be stopped on its own), labelled ``benchtop.dev/role=rmq`` and
``benchtop.dev/node=rmq1..3``, each behind a headless Service of the node's
name. The Helm chart creates them; this driver only operates them:

==========  ==============================================================
stop        scale the node's StatefulSet to 0 (a clean shutdown)
start       scale it back to 1
kill        scale to 0 and delete the pod with no grace period
restart     delete the pod; the StatefulSet starts a new one
pause       SIGSTOP the Erlang VM inside the pod (the pod shares its process
            namespace and has no liveness probe, so nothing restarts it)
disconnect  label the pod ``benchtop.dev/net=isolated``; the chart's deny-all
            NetworkPolicy selects that label and its allow policies exclude it
==========  ==============================================================

Sandboxes are bare Pods named ``bt-sbx-<sid>-sbxN`` with hostname ``sbxN`` under
a headless Service ``bt-sbx-<sid>``. Each node has a ConfigMap holding its
config files (and remembering its image while it is stopped) and, unless
``BENCHTOP_K8S_SANDBOX_STORAGE=emptydir``, a PVC for its data so an upgrade
keeps it. Everything a sandbox owns carries ``benchtop.dev/sandbox=<sid>`` and,
when the controller knows its Deployment, an owner reference to it, so
uninstalling the release removes leftovers too.
"""

from __future__ import annotations

import logging
import os
import secrets
import time
from datetime import datetime, timezone

from .controller import COOKIE, Driver, NodeError, image_ref

log = logging.getLogger("benchtop.rabbitmq.controller.k8s")

SA_NAMESPACE = "/var/run/secrets/kubernetes.io/serviceaccount/namespace"
ERLANG = ("beam.smp", "epmd", "erl_child_setup", "inet_gethost")
ISOLATED = "isolated"


def _signal_script(sig: str) -> str:
    """Send ``sig`` to the Erlang processes in the pod, never to this shell."""
    names = "|".join(ERLANG)
    return (
        'for p in /proc/[0-9]*; do pid=${p#/proc/}; [ "$pid" = "$$" ] && continue; '
        'c=$(cat "$p/comm" 2>/dev/null) || continue; '
        f'case "$c" in {names}) kill -{sig} "$pid" 2>/dev/null;; esac; done; true'
    )


def _env_int(name: str) -> int | None:
    v = os.getenv(name, "").strip()
    return int(v) if v else None


class KubernetesDriver(Driver):
    name = "kubernetes"

    def __init__(self) -> None:
        from kubernetes import client, config

        try:
            config.load_incluster_config()
        except config.ConfigException:
            config.load_kube_config()
        self.k = client
        self.core = client.CoreV1Api()
        self.apps = client.AppsV1Api()
        ns = os.getenv("BENCHTOP_K8S_NAMESPACE", "")
        if not ns and os.path.exists(SA_NAMESPACE):
            ns = open(SA_NAMESPACE).read().strip()
        self.ns = ns or "default"
        self.instance = os.getenv("BENCHTOP_K8S_INSTANCE", "benchtop")
        self.domain = os.getenv("BENCHTOP_K8S_CLUSTER_DOMAIN", "cluster.local")
        self.perf_image = os.getenv("BENCHTOP_RABBITMQ_PERFTEST_IMAGE", "pivotalrabbitmq/perf-test:latest")
        self.storage = os.getenv("BENCHTOP_K8S_SANDBOX_STORAGE", "pvc").lower()
        self.storage_class = os.getenv("BENCHTOP_K8S_SANDBOX_STORAGE_CLASS", "")
        self.storage_size = os.getenv("BENCHTOP_K8S_SANDBOX_STORAGE_SIZE", "1Gi")
        self.memory = os.getenv("BENCHTOP_K8S_SANDBOX_MEMORY", "768Mi")
        self.pull_secret = os.getenv("BENCHTOP_K8S_IMAGE_PULL_SECRET", "")
        # On OpenShift leave these empty: the restricted SCC assigns the UID and fsGroup.
        self.run_as_user = _env_int("BENCHTOP_K8S_RUN_AS_USER")
        self.fs_group = _env_int("BENCHTOP_K8S_FS_GROUP")
        self.owner = self._owner_ref(os.getenv("BENCHTOP_K8S_OWNER_DEPLOYMENT", ""))

    # ------------------------------------------------------------ helpers
    def _owner_ref(self, deployment: str):
        if not deployment:
            return None
        try:
            d = self.apps.read_namespaced_deployment(deployment, self.ns)
            return [self.k.V1OwnerReference(api_version="apps/v1", kind="Deployment", name=deployment, uid=d.metadata.uid, block_owner_deletion=False)]
        except Exception as e:
            log.warning("no owner reference for sandboxes (%s): %s", deployment, e)
            return None

    def _labels(self, role: str, **extra: str) -> dict[str, str]:
        return {"benchtop.dev/instance": self.instance, "benchtop.dev/role": role, "app.kubernetes.io/part-of": "benchtop", **extra}

    @staticmethod
    def _selector(labels: dict[str, str]) -> str:
        return ",".join(f"{k}={v}" for k, v in labels.items())

    def _missing(self, e: Exception) -> bool:
        return isinstance(e, self.k.ApiException) and e.status == 404

    def _pods(self, **labels: str) -> list:
        sel = self._selector({"benchtop.dev/instance": self.instance, **labels})
        return self.core.list_namespaced_pod(self.ns, label_selector=sel).items

    def _pod(self, node: str, sandbox: str | None):
        if sandbox:
            pods = self._pods(**{"benchtop.dev/role": "sandbox", "benchtop.dev/sandbox": sandbox, "benchtop.dev/node": node})
        else:
            pods = self._pods(**{"benchtop.dev/role": "rmq", "benchtop.dev/node": node})
        live = [p for p in pods if not p.metadata.deletion_timestamp]
        return (live or pods or [None])[0]

    def _sts(self, node: str):
        sel = self._selector(self._labels("rmq", **{"benchtop.dev/node": node}))
        items = self.apps.list_namespaced_stateful_set(self.ns, label_selector=sel).items
        if not items:
            raise NodeError(404, f"No node `{node}`")
        return items[0]

    def _scale(self, node: str, replicas: int) -> None:
        sts = self._sts(node)
        self.apps.patch_namespaced_stateful_set_scale(sts.metadata.name, self.ns, {"spec": {"replicas": replicas}})

    def _delete_pod(self, name: str, grace: int) -> None:
        try:
            self.core.delete_namespaced_pod(name, self.ns, grace_period_seconds=grace)
        except Exception as e:
            if not self._missing(e):
                raise

    def _wait_gone(self, name: str, timeout: float = 120) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                self.core.read_namespaced_pod(name, self.ns)
            except Exception as e:
                if self._missing(e):
                    return
                raise
            time.sleep(1)
        raise NodeError(504, f"pod {name} did not go away in {int(timeout)} s")

    @staticmethod
    def _pod_status(pod) -> str:
        """Docker-style container states, which the lessons and checks speak."""
        if pod is None:
            return "exited"
        if pod.metadata.deletion_timestamp:
            return "exiting"
        if (pod.metadata.annotations or {}).get("benchtop.dev/paused") == "true":
            return "paused"
        phase = (pod.status.phase or "").lower()
        if phase == "running":
            for cs in pod.status.container_statuses or []:
                if cs.name == "rabbitmq":
                    return "running" if cs.state and cs.state.running else "restarting"
            return "running"
        if phase == "pending":
            return "created"
        if phase in ("succeeded", "failed"):
            return "exited"
        return phase or "unknown"

    def _patch_pod(self, pod, labels: dict | None = None, annotations: dict | None = None) -> None:
        meta = {}
        if labels is not None:
            meta["labels"] = labels
        if annotations is not None:
            meta["annotations"] = annotations
        self.core.patch_namespaced_pod(pod.metadata.name, self.ns, {"metadata": meta})

    def _raw_exec(self, pod_name: str, command: list[str], timeout: float) -> tuple[int, str]:
        from kubernetes.stream import stream

        resp = stream(self.core.connect_get_namespaced_pod_exec, pod_name, self.ns, container="rabbitmq", command=command,
                      stderr=True, stdout=True, stdin=False, tty=False, _preload_content=False)
        out: list[str] = []
        deadline = time.monotonic() + timeout + 5
        try:
            while resp.is_open() and time.monotonic() < deadline:
                resp.update(timeout=1)
                if resp.peek_stdout():
                    out.append(resp.read_stdout())
                if resp.peek_stderr():
                    out.append(resp.read_stderr())
            code = resp.returncode
        finally:
            resp.close()
        return (code if code is not None else 124), "".join(out)

    # ------------------------------------------------------------ the Driver interface
    def ping(self) -> None:
        self.core.list_namespaced_pod(self.ns, limit=1)

    def node_names(self, sandbox: str | None = None) -> list[str]:
        if sandbox:
            cms = self.core.list_namespaced_config_map(self.ns, label_selector=self._selector(self._labels("sandbox", **{"benchtop.dev/sandbox": sandbox}))).items
            return sorted(cm.metadata.labels["benchtop.dev/node"] for cm in cms)
        sel = self._selector(self._labels("rmq"))
        return sorted(s.metadata.labels["benchtop.dev/node"] for s in self.apps.list_namespaced_stateful_set(self.ns, label_selector=sel).items)

    def status(self, node: str, sandbox: str | None = None) -> str:
        if not sandbox:
            self._sts(node)  # 404 for unknown nodes
        return self._pod_status(self._pod(node, sandbox))

    def detached(self, node: str, sandbox: str | None = None) -> bool:
        pod = self._pod(node, sandbox)
        return bool(pod and (pod.metadata.labels or {}).get("benchtop.dev/net") == ISOLATED)

    def exec(self, node: str, argv: list[str], timeout: float = 30, sandbox: str | None = None) -> dict:
        pod = self._pod(node, sandbox)
        status = self._pod_status(pod)
        if pod is None and not sandbox:
            self._sts(node)
        if status != "running":
            return {"code": 1, "output": f"{node} is not running (container {status}).", "duration_ms": 0}
        started = time.monotonic()
        code, out = self._raw_exec(pod.metadata.name, ["timeout", str(int(timeout)), *argv], timeout)
        if code == 124:
            out += f"\n(timed out after {int(timeout)} s)"
        return {"code": code, "output": out[-60_000:], "duration_ms": round((time.monotonic() - started) * 1000)}

    def node_op(self, op: str, node: str, sandbox: str | None = None, image: str | None = None) -> str:  # noqa: C901
        if sandbox:
            return self._sandbox_op(op, node, sandbox, image)
        pod = self._pod(node, None)
        if op == "stop":
            self._scale(node, 0)
        elif op == "start":
            self._scale(node, 1)
        elif op == "kill":
            self._scale(node, 0)
            if pod:
                self._delete_pod(pod.metadata.name, 0)
        elif op == "restart":
            self._sts(node)
            if pod:
                self._delete_pod(pod.metadata.name, 60)
        else:
            self._pod_level(op, node, pod)
        time.sleep(1)
        return self.status(node)

    def _pod_level(self, op: str, node: str, pod) -> None:
        """pause / unpause / disconnect / connect: things done to a running pod."""
        if pod is None:
            raise NodeError(409, f"{node} has no running pod.")
        if op == "pause":
            self._raw_exec(pod.metadata.name, ["sh", "-c", _signal_script("STOP")], 15)
            self._patch_pod(pod, annotations={"benchtop.dev/paused": "true"})
        elif op == "unpause":
            self._raw_exec(pod.metadata.name, ["sh", "-c", _signal_script("CONT")], 15)
            self._patch_pod(pod, annotations={"benchtop.dev/paused": None})
        elif op == "disconnect":
            self._patch_pod(pod, labels={"benchtop.dev/net": ISOLATED})
        elif op == "connect":
            self._patch_pod(pod, labels={"benchtop.dev/net": None})
        else:
            raise NodeError(400, f"{op} is not supported here")

    # ------------------------------------------------------------ PerfTest
    def _perf_pod(self, args: list[str], seconds: int, detached: bool) -> str:
        name = f"bt-perf-{secrets.token_hex(4)}"
        mem = "768Mi" if detached else "512Mi"
        pod = self.k.V1Pod(
            metadata=self.k.V1ObjectMeta(name=name, labels=self._labels("perf"), owner_references=self.owner),
            spec=self.k.V1PodSpec(
                restart_policy="Never",
                active_deadline_seconds=seconds + 120,
                image_pull_secrets=[self.k.V1LocalObjectReference(name=self.pull_secret)] if self.pull_secret else None,
                security_context=self._pod_security(),
                containers=[self.k.V1Container(
                    name="perf-test", image=self.perf_image, args=[*args, "-z", str(seconds)],
                    resources=self.k.V1ResourceRequirements(requests={"cpu": "100m", "memory": "256Mi"}, limits={"memory": mem}),
                    security_context=self._container_security(),
                )],
            ),
        )
        self.core.create_namespaced_pod(self.ns, pod)
        return name

    def perf_run(self, args: list[str], seconds: int) -> str:
        name = self._perf_pod(args, seconds, detached=False)
        try:
            deadline = time.monotonic() + seconds + 120
            while time.monotonic() < deadline:
                p = self.core.read_namespaced_pod(name, self.ns)
                if p.status.phase in ("Succeeded", "Failed"):
                    break
                time.sleep(2)
            try:
                return self.core.read_namespaced_pod_log(name, self.ns, container="perf-test", tail_lines=2000)
            except Exception as e:
                return f"(could not read PerfTest output: {e})"
        finally:
            self._delete_pod(name, 0)

    def perf_start(self, args: list[str], seconds: int) -> None:
        self._perf_pod(args, seconds, detached=True)

    def perf_clear(self) -> None:
        for p in self._pods(**{"benchtop.dev/role": "perf"}):
            self._delete_pod(p.metadata.name, 0)

    # ------------------------------------------------------------ sandboxes
    def _pod_security(self):
        return self.k.V1PodSecurityContext(
            run_as_non_root=True, run_as_user=self.run_as_user, fs_group=self.fs_group,
            seccomp_profile=self.k.V1SeccompProfile(type="RuntimeDefault"),
        )

    def _container_security(self):
        return self.k.V1SecurityContext(allow_privilege_escalation=False, capabilities=self.k.V1Capabilities(drop=["ALL"]))

    def _sbx_name(self, sid: str, node: str | None = None) -> str:
        return f"bt-sbx-{sid}" + (f"-{node}" if node else "")

    def _sandbox_pod(self, sid: str, node: str, image: str, files: list[str]):
        k = self.k
        svc = self._sbx_name(sid)
        labels = self._labels("sandbox", **{"benchtop.dev/sandbox": sid, "benchtop.dev/node": node})
        volumes = [k.V1Volume(name="config", config_map=k.V1ConfigMapVolumeSource(name=self._sbx_name(sid, node)))]
        if self.storage == "pvc":
            volumes.append(k.V1Volume(name="data", persistent_volume_claim=k.V1PersistentVolumeClaimVolumeSource(claim_name=f"{self._sbx_name(sid, node)}-data")))
        else:
            volumes.append(k.V1Volume(name="data", empty_dir=k.V1EmptyDirVolumeSource(size_limit="1Gi")))
        # Config files go in one by one (subPath) so the image's conf.d defaults stay.
        mounts = [k.V1VolumeMount(name="data", mount_path="/var/lib/rabbitmq")]
        mounts += [k.V1VolumeMount(name="config", mount_path=f"/etc/rabbitmq/{f}", sub_path=f, read_only=True) for f in files]
        env = [
            k.V1EnvVar(name="RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS", value=f"-setcookie {COOKIE}"),
            k.V1EnvVar(name="RABBITMQ_CTL_ERL_ARGS", value=f"-setcookie {COOKIE}"),
            k.V1EnvVar(name="RABBITMQ_NODENAME", value=f"rabbit@{node}"),
            k.V1EnvVar(name="RABBITMQ_LOGS", value="-"),
            k.V1EnvVar(name="HOME", value="/var/lib/rabbitmq"),
        ]
        return k.V1Pod(
            metadata=k.V1ObjectMeta(name=self._sbx_name(sid, node), labels=labels, annotations={"benchtop.dev/image": image}, owner_references=self.owner),
            spec=k.V1PodSpec(
                hostname=node, subdomain=svc,
                # "sbx2" must resolve from sbx1, as it does on a Docker network.
                dns_config=k.V1PodDNSConfig(searches=[f"{svc}.{self.ns}.svc.{self.domain}"]),
                share_process_namespace=True,
                enable_service_links=False,
                termination_grace_period_seconds=60,
                image_pull_secrets=[k.V1LocalObjectReference(name=self.pull_secret)] if self.pull_secret else None,
                security_context=self._pod_security(),
                volumes=volumes,
                containers=[k.V1Container(
                    name="rabbitmq", image=image_ref(image), env=env, volume_mounts=mounts,
                    ports=[k.V1ContainerPort(container_port=p, name=n) for p, n in ((5672, "amqp"), (15672, "http"), (4369, "epmd"), (25672, "dist"))],
                    resources=k.V1ResourceRequirements(requests={"cpu": "100m", "memory": "256Mi"}, limits={"memory": self.memory}),
                    security_context=self._container_security(),
                    # Readiness only: a paused or partitioned node must stay put, not be restarted.
                    readiness_probe=k.V1Probe(_exec=k.V1ExecAction(command=["rabbitmq-diagnostics", "-q", "ping"]), period_seconds=10, timeout_seconds=8),
                )],
            ),
        )

    def _node_cm(self, sid: str, node: str):
        try:
            return self.core.read_namespaced_config_map(self._sbx_name(sid, node), self.ns)
        except Exception as e:
            if self._missing(e):
                raise NodeError(404, f"No node `{node}` in sandbox {sid}")
            raise

    def _start_sandbox_node(self, sid: str, node: str, image: str | None = None) -> None:
        cm = self._node_cm(sid, node)
        ann = cm.metadata.annotations or {}
        image = image or ann.get("benchtop.dev/image", "rabbitmq:3.13-management")
        self.core.patch_namespaced_config_map(cm.metadata.name, self.ns, {"metadata": {"annotations": {"benchtop.dev/image": image, "benchtop.dev/stopped": None}}})
        self.core.create_namespaced_pod(self.ns, self._sandbox_pod(sid, node, image, sorted((cm.data or {}).keys())))

    def _sandbox_op(self, op: str, node: str, sid: str, image: str | None) -> str:
        cm = self._node_cm(sid, node)
        pod = self._pod(node, sid)
        name = self._sbx_name(sid, node)
        if op in ("stop", "kill"):
            self.core.patch_namespaced_config_map(cm.metadata.name, self.ns, {"metadata": {"annotations": {"benchtop.dev/stopped": "true"}}})
            if pod:
                self._delete_pod(name, 60 if op == "stop" else 0)
                if op == "stop":
                    self._wait_gone(name)
        elif op == "start":
            if pod is None or pod.metadata.deletion_timestamp:
                if pod is not None:
                    self._wait_gone(name)
                self._start_sandbox_node(sid, node)
        elif op in ("restart", "upgrade"):
            if op == "upgrade" and self.storage != "pvc":
                raise NodeError(409, "Sandbox nodes here keep their data in an emptyDir, so an upgrade would lose it; ask the operator to enable sandbox PVCs.")
            if pod:
                self._delete_pod(name, 60)
                self._wait_gone(name)
            self._start_sandbox_node(sid, node, image if op == "upgrade" else None)
        else:
            self._pod_level(op, node, pod)
        time.sleep(1)
        return self._pod_status(self._pod(node, sid))

    def sandbox_create(self, sid: str, names: list[str], files: dict[str, dict[str, str]], images: dict[str, str]) -> None:
        k = self.k
        svc = self._sbx_name(sid)
        labels = self._labels("sandbox", **{"benchtop.dev/sandbox": sid})
        self.core.create_namespaced_service(self.ns, k.V1Service(
            metadata=k.V1ObjectMeta(name=svc, labels=labels, owner_references=self.owner),
            spec=k.V1ServiceSpec(cluster_ip="None", publish_not_ready_addresses=True, selector=labels,
                                 ports=[k.V1ServicePort(name=n, port=p) for p, n in ((5672, "amqp"), (15672, "http"), (4369, "epmd"), (25672, "dist"))]),
        ))
        for n in names:
            node_labels = labels | {"benchtop.dev/node": n}
            self.core.create_namespaced_config_map(self.ns, k.V1ConfigMap(
                metadata=k.V1ObjectMeta(name=self._sbx_name(sid, n), labels=node_labels, annotations={"benchtop.dev/image": images[n]}, owner_references=self.owner),
                data=files[n],
            ))
            if self.storage == "pvc":
                self.core.create_namespaced_persistent_volume_claim(self.ns, k.V1PersistentVolumeClaim(
                    metadata=k.V1ObjectMeta(name=f"{self._sbx_name(sid, n)}-data", labels=node_labels, owner_references=self.owner),
                    spec=k.V1PersistentVolumeClaimSpec(access_modes=["ReadWriteOnce"], storage_class_name=self.storage_class or None,
                                                       resources=k.V1VolumeResourceRequirements(requests={"storage": self.storage_size})),
                ))
            self.core.create_namespaced_pod(self.ns, self._sandbox_pod(sid, n, images[n], sorted(files[n])))

    def sandbox_delete(self, sid: str) -> None:
        sel = self._selector(self._labels("sandbox", **{"benchtop.dev/sandbox": sid}))
        pods = self.core.list_namespaced_pod(self.ns, label_selector=sel).items
        for p in pods:
            self._delete_pod(p.metadata.name, 0)
        for p in pods:  # a new sandbox with the same id reuses these names
            try:
                self._wait_gone(p.metadata.name, 60)
            except NodeError:
                pass
        for kind, lister, deleter in (
            ("service", self.core.list_namespaced_service, self.core.delete_namespaced_service),
            ("configmap", self.core.list_namespaced_config_map, self.core.delete_namespaced_config_map),
            ("pvc", self.core.list_namespaced_persistent_volume_claim, self.core.delete_namespaced_persistent_volume_claim),
        ):
            for item in lister(self.ns, label_selector=sel).items:
                try:
                    deleter(item.metadata.name, self.ns)
                except Exception as e:
                    if not self._missing(e):
                        log.warning("could not delete sandbox %s %s: %s", kind, item.metadata.name, e)

    def sandbox_list(self) -> list[dict]:
        out: dict[str, datetime] = {}
        sel = self._selector(self._labels("sandbox"))
        for cm in self.core.list_namespaced_config_map(self.ns, label_selector=sel).items:
            sid = cm.metadata.labels.get("benchtop.dev/sandbox", "")
            created = cm.metadata.creation_timestamp or datetime.now(timezone.utc)
            if sid and (sid not in out or created < out[sid]):
                out[sid] = created
        return [{"sid": k, "created": v.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")} for k, v in out.items()]

    def sandbox_nodes(self, sid: str) -> list[dict]:
        out = []
        for n in self.node_names(sid):
            cm = self._node_cm(sid, n)
            out.append({"node": n, "container": self._pod_status(self._pod(n, sid)), "image": (cm.metadata.annotations or {}).get("benchtop.dev/image")})
        return out

    def sandbox_logs(self, sid: str, node: str, tail: int) -> tuple[str, str]:
        self._node_cm(sid, node)
        pod = self._pod(node, sid)
        if pod is None:
            return "exited", ""
        try:
            logs = self.core.read_namespaced_pod_log(pod.metadata.name, self.ns, container="rabbitmq", tail_lines=tail)
        except Exception as e:
            logs = f"(no logs yet: {getattr(e, 'reason', e)})"
        return self._pod_status(pod), logs
